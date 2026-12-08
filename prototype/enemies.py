"""Enemy archetypes, bosses and encounter rosters (no pygame).

INTERFACE (used by world.py / expedition.py — keep stable):
  make_enemy(kind, affinity, rng, elite=False) -> world.Enemy
  room_roster(floor, room, elite, rng) -> list of waves; wave = [(kind, Element, elite)]
  boss_for_floor(floor, rng) -> kind
  RELIC_OF[boss_kind] -> moveset id of the relic it leaves (Unblessed only)
  ARCHETYPES[kind] -> data dict (name, hp, speed, collider, hurt, poise, gold, look,
                       behavior class, boss flag, fragment name, description)

Behaviours subclass `Behavior`. Each update sets `e.tele` (telegraphs for the
renderer) and `e.status` (short UI label: "", WINDUP, ATTACK, OPEN, GUARD,
CASTING, BLINK, RECOVER, DASH, LEAP, PHASE, COUNTER). Openings (`e.opening`)
are set ONLY inside explicitly telegraphed windows listed per class in
`OPEN_PATTERNS`. Archetype is independent of elemental affinity.

Telegraph dict schema (e.tele entries):
  {"shape": "ring"|"circle"|"arc"|"line", "x", "y", "r", "progress": 0..1,
   "angle": radians (arc/line), "half": degrees (arc), "length": px (line)}
  ring = outline of an area that will be hit; circle = filled target zone;
  arc = frontal sector; line = lunge/charge lane or aimed shot (r = lane width).

Fairness rules followed by every behaviour: each damaging action is preceded
by >= 0.4 s of published telegraph; nothing attacks while spawning; AIs read
only current positions (never future input); ranged attacks fire only with
line of sight; no contact damage.
"""
from __future__ import annotations

import math
import random

from . import config as C
from .rules import Element
from .world import Enemy, angle_diff, clamp, norm, segment_hits_rect


# ==========================================================================
# Telegraph constructors
# ==========================================================================
def t_ring(x, y, r, p):
    return dict(shape="ring", x=x, y=y, r=r, progress=p)


def t_circle(x, y, r, p):
    return dict(shape="circle", x=x, y=y, r=r, progress=p)


def t_arc(x, y, r, angle, half_deg, p):
    return dict(shape="arc", x=x, y=y, r=r, angle=angle, half=half_deg, progress=p)


def t_line(x, y, angle, length, width, p):
    return dict(shape="line", x=x, y=y, angle=angle, length=length, r=width, progress=p)


# ==========================================================================
# Base behaviour
# ==========================================================================
class Behavior:
    """Base behaviour: subclasses override update(); hooks are optional."""

    def update(self, world, e: Enemy, dt: float) -> None:
        e.tele = []

    def incoming(self, world, e: Enemy, hit: dict) -> str | None:
        """Called before damage. Return 'guard' or 'parry' to stop the hit, else None."""
        return None

    def on_damaged(self, world, e: Enemy, result, hit: dict) -> None:
        pass

    def on_stagger(self, world, e: Enemy) -> None:
        pass

    def on_parried(self, world, e: Enemy) -> None:
        """The player parried this enemy's attack: expose it briefly."""
        e.opening = max(e.opening, 0.9)
        e.state, e.timer = "recover", 0.9
        e.tele = []

    def on_death(self, world, e: Enemy) -> None:
        pass

    # ---- helpers ----------------------------------------------------------
    @staticmethod
    def to_player(world, e: Enemy):
        p = world.player
        dx, dy = p.x - e.x, p.y - e.y
        d = math.hypot(dx, dy)
        ux, uy = norm(dx, dy)
        return d, ux, uy

    @staticmethod
    def step(world, e: Enemy, ux: float, uy: float, dt: float, mult: float = 1.0) -> None:
        world.move(e, ux * e.speed * mult * dt, uy * e.speed * mult * dt)


class Dummy(Behavior):
    """Training target: never attacks (tests and calibration)."""

    def update(self, world, e, dt):
        e.tele = []
        e.status = "OPEN" if e.opening > 0 else ""


class PatternAI(Behavior):
    """Chase + seeded pattern selection with anti-repeat. Each pattern is a
    generator that yields once per update; `wait` publishes telegraphs/status."""

    turn = 8.0                    # facing turn rate (rad/s)
    keep = (30.0, 60.0)           # preferred distance band
    rest = (0.5, 1.0)             # idle time between patterns
    rest2: tuple | None = None    # phase-2 rest
    OPEN_PATTERNS: set = set()

    def __init__(self):
        self.gen = None
        self.dt = C.SIM_DT
        self.history: list[str] = []
        self.phase2 = False
        self.parried_flag = False

    # ---- main loop ------------------------------------------------------
    def update(self, world, e, dt):
        self.dt = dt
        self.face(world, e, dt)
        if e.state == "recover" and self.gen is None:       # after stagger / being parried
            e.tele = []
            e.guard = 0.0
            e.status = "OPEN" if e.opening > 0 else "RECOVER"
            e.timer -= dt
            if e.timer <= 0:
                e.state = "chase"
                e.timer = world.rng.uniform(*self._rest())
            return
        if self.gen is not None:
            try:
                next(self.gen)
                return
            except StopIteration:
                self.gen = None
                e.guard = 0.0
                e.state = "chase"
                e.timer = world.rng.uniform(*self._rest())
        e.state = "chase"
        e.tele = []
        e.guard = 0.0
        e.status = "OPEN" if e.opening > 0 else ""
        if self.check_phase(world, e):
            return
        e.timer -= dt
        self.chase(world, e, dt)
        if e.timer <= 0:
            name = self.choose(world, e)
            if name is None:
                e.timer = 0.25
                return
            self.history.append(name)
            e.state = name
            self.parried_flag = False
            self.gen = getattr(self, "pat_" + name)(world, e)
            try:
                next(self.gen)
            except StopIteration:
                self.gen = None

    def _rest(self):
        return self.rest2 if (self.phase2 and self.rest2) else self.rest

    def check_phase(self, world, e) -> bool:
        return False

    # ---- selection --------------------------------------------------------
    def options(self, world, e, d: float, los: bool) -> list[tuple[str, float]]:
        return []

    def choose(self, world, e) -> str | None:
        p = world.player
        d = math.hypot(p.x - e.x, p.y - e.y)
        los = world.los(e.x, e.y, p.x, p.y)
        opts = [(n, w) for n, w in self.options(world, e, d, los) if w > 0]
        return self.pick(world.rng, opts, self.history)

    @staticmethod
    def pick(rng: random.Random, opts, history) -> str | None:
        """Weighted seeded choice; never the same pattern three times in a row
        (unless it is the only option)."""
        if len(history) >= 2 and history[-1] == history[-2]:
            filtered = [(n, w) for n, w in opts if n != history[-1]]
            if filtered:
                opts = filtered
        if not opts:
            return None
        total = sum(w for _, w in opts)
        r = rng.uniform(0, total)
        for n, w in opts:
            r -= w
            if r <= 0:
                return n
        return opts[-1][0]

    # ---- movement / navigation ---------------------------------------------
    def face(self, world, e, dt):
        p = world.player
        want = math.atan2(p.y - e.y, p.x - e.x)
        delta = (want - e.facing + math.pi) % math.tau - math.pi
        e.facing += clamp(delta, -self.turn * dt, self.turn * dt)

    @staticmethod
    def _blocked(world, e, tx, ty) -> bool:
        return any(segment_hits_rect(e.x, e.y, tx, ty, r, pad=e.collider * 0.8)
                   for r in world.layout.pillars)

    def _waypoint(self, world, e, tx, ty):
        pillars = world.layout.pillars
        blockers = [r for r in pillars if segment_hits_rect(e.x, e.y, tx, ty, r, pad=e.collider * 0.8)]
        rect = min(blockers, key=lambda r: math.hypot(r.x + r.w / 2 - e.x, r.y + r.h / 2 - e.y))
        pad = e.collider + 7
        ax, ay, aw, ah = C.ARENA
        corners = []
        for cx, cy in ((rect.x - pad, rect.y - pad), (rect.right + pad, rect.y - pad),
                       (rect.x - pad, rect.bottom + pad), (rect.right + pad, rect.bottom + pad)):
            corners.append((clamp(cx, ax + e.collider + 1, ax + aw - e.collider - 1),
                            clamp(cy, ay + e.collider + 1, ay + ah - e.collider - 1)))
        corners = [c for c in corners if math.hypot(c[0] - e.x, c[1] - e.y) > 8] or corners
        visible = [c for c in corners if not any(
            segment_hits_rect(e.x, e.y, c[0], c[1], q, pad=e.collider * 0.6) for q in pillars)]
        cands = visible or corners
        best = min(cands, key=lambda c: math.hypot(c[0] - e.x, c[1] - e.y)
                   + math.hypot(tx - c[0], ty - c[1]))
        return (best[0], best[1], world.time + 0.8)

    def nav_dir(self, world, e, tx, ty):
        """Direction toward (tx, ty), routing around a blocking pillar via a corner."""
        if not self._blocked(world, e, tx, ty):
            e.data.pop("wp", None)
            return norm(tx - e.x, ty - e.y)
        wp = e.data.get("wp")
        if wp is None or world.time > wp[2] or math.hypot(wp[0] - e.x, wp[1] - e.y) < 6:
            wp = self._waypoint(world, e, tx, ty)
            e.data["wp"] = wp
        return norm(wp[0] - e.x, wp[1] - e.y)

    def go(self, world, e, ux, uy, dt, mult=1.0):
        """Move with stall detection: if progress stalls, sidestep briefly."""
        if world.time < e.data.get("side_until", -1.0):
            s = e.data.get("side_sign", 1)
            ux, uy = -uy * s, ux * s
        ox, oy = e.x, e.y
        expect = e.speed * mult * dt
        self.step(world, e, ux, uy, dt, mult)
        moved = math.hypot(e.x - ox, e.y - oy)
        if expect > 0.2 and (ux or uy) and moved < expect * 0.25:
            e.data["stall"] = e.data.get("stall", 0.0) + dt
            if e.data["stall"] > 0.3:
                e.data["stall"] = 0.0
                e.data["side_until"] = world.time + 0.4
                e.data["side_sign"] = -e.data.get("side_sign", 1)
                e.data.pop("wp", None)
        else:
            e.data["stall"] = 0.0

    def chase(self, world, e, dt):
        p = world.player
        d, ux, uy = self.to_player(world, e)
        lo, hi = self.keep
        los = world.los(e.x, e.y, p.x, p.y)
        if not los or d > hi:
            dx, dy = self.nav_dir(world, e, p.x, p.y)
            self.go(world, e, dx, dy, dt)
        elif d < lo:
            self.go(world, e, -ux, -uy, dt, 0.8)
        else:
            s = e.data.setdefault("strafe", world.rng.choice((-1, 1)))
            self.go(world, e, -uy * s, ux * s, dt, 0.45)

    # ---- pattern building blocks -------------------------------------------
    def wait(self, e, t, status, tele=None, open_=False, guard=False, stop=None):
        """Yield for t seconds publishing status/telegraphs. open_: exposed window.
        guard: e.guard > 0 for the duration. stop(): early exit condition."""
        el = 0.0
        while el < t:
            el = min(t, el + self.dt)
            prog = el / t
            e.status = status
            e.tele = tele(prog) if tele else []
            if open_:
                e.opening = max(e.opening, t - el)
            if guard:
                e.guard = t - el + 1e-3
            yield
            if stop is not None and stop():
                break
        if guard:
            e.guard = 0.0

    def lunge(self, world, e, ang, speed, t, power, radius, kb=160.0):
        """Fast committed movement with a hitbox. Returns True if it connected
        (not dodged)."""
        dodges0 = world.stats["dodges"]
        e.aim = (math.cos(ang), math.sin(ang))
        s = world.enemy_strike(e, "ring", radius, power, life=max(0.06, t), follow=True,
                               knockback=kb)
        el = 0.0
        while el < t:
            el += self.dt
            world.move(e, math.cos(ang) * speed * self.dt, math.sin(ang) * speed * self.dt)
            e.status = "ATTACK"
            e.tele = []
            yield
        return world.player.id in s.hit_ids and world.stats["dodges"] == dodges0

    def swing(self, world, e, ang, reach, half, power, kb=120.0):
        """Telegraphed-elsewhere melee arc; yields until resolved, returns hit."""
        dodges0 = world.stats["dodges"]
        e.aim = (math.cos(ang), math.sin(ang))
        s = world.enemy_strike(e, "arc", reach, power, life=0.12, half_angle_deg=half,
                               angle=ang, follow=True, knockback=kb)
        yield from self.wait(e, 0.14, "ATTACK")
        return world.player.id in s.hit_ids and world.stats["dodges"] == dodges0

    # ---- guard / parry ---------------------------------------------------------
    @staticmethod
    def frontal(e, hit) -> bool:
        """Attack travels against the enemy's facing (comes from the front)."""
        return angle_diff(hit.get("angle", 0.0), e.facing + math.pi) <= math.radians(
            e.guard_half_angle)

    def drop(self, e):
        self.gen = None
        e.guard = 0.0
        e.tele = []

    def on_stagger(self, world, e):
        self.drop(e)

    def on_parried(self, world, e):
        self.drop(e)
        super().on_parried(world, e)


# ==========================================================================
# Ordinary archetypes
# ==========================================================================
class Brute(PatternAI):
    """Slow heavy attacker. Slam: ring telegraph, then exposed recovery.
    Charge: lane telegraph; exposed only if the charge whiffs."""
    keep = (30.0, 46.0)
    rest = (0.5, 1.0)
    OPEN_PATTERNS = {"slam", "charge"}

    def options(self, world, e, d, los):
        o = []
        if d < 58:
            o.append(("slam", 3))
        if 90 < d < 230 and los:
            o.append(("charge", 2))
        return o

    def pat_slam(self, world, e):
        r = 48 * (1.15 if e.elite else 1.0)
        yield from self.wait(e, 0.8, "WINDUP", lambda p: [t_ring(e.x, e.y, r, p)])
        world.enemy_strike(e, "ring", r, 18, life=0.1, knockback=220)
        world.shake = max(world.shake, 2.5)
        if e.elite:      # elite: aftershock with its own telegraph
            r2 = r * 1.4
            yield from self.wait(e, 0.45, "WINDUP", lambda p: [t_ring(e.x, e.y, r2, p)])
            world.enemy_strike(e, "ring", r2, 12, life=0.1, knockback=200)
        yield from self.wait(e, 1.0, "OPEN", open_=True)

    def pat_charge(self, world, e):
        d, ux, uy = self.to_player(world, e)
        ang = math.atan2(uy, ux)
        length = min(220.0, d + 40.0)
        e.aim = (ux, uy)
        yield from self.wait(e, 0.7, "WINDUP",
                             lambda p: [t_line(e.x, e.y, ang, length, e.hurt * 2, p)])
        hit = yield from self.lunge(world, e, ang, 280.0, length / 280.0, 16, e.hurt + 6, kb=240)
        if hit:
            yield from self.wait(e, 0.7, "RECOVER")
        else:
            yield from self.wait(e, 0.9, "OPEN", open_=True)      # whiffed: exhausted


class Caster(PatternAI):
    """Keeps distance. Orb volley (exposed while channelling), delayed rune at
    the player's position, telegraphed blink away when crowded."""
    keep = (110.0, 180.0)
    rest = (0.7, 1.2)
    OPEN_PATTERNS = {"volley"}

    def options(self, world, e, d, los):
        o = []
        if d < 60 and world.time >= e.data.get("blink_cd", 0.0):
            o.append(("blink", 5))
        if los and d < 260:
            o.append(("volley", 3))
            o.append(("rune", 2))
        return o

    def pat_volley(self, world, e):
        d, ux, uy = self.to_player(world, e)
        base = math.atan2(uy, ux)
        n = 5 if e.elite else 3
        spread = math.radians(14)
        angs = [base + (k - (n - 1) / 2) * spread for k in range(n)]
        yield from self.wait(e, 0.7, "CASTING",
                             lambda p: [t_line(e.x, e.y, a, 90, 4, p) for a in angs], open_=True)
        p = world.player
        if world.los(e.x, e.y, p.x, p.y):
            for a in angs:
                world.enemy_bolt(e, a, 165.0, 5.0, 13)
        yield from self.wait(e, 0.9, "RECOVER")

    def pat_rune(self, world, e):
        p = world.player
        pts = [(p.x, p.y)]
        if e.elite:
            d, ux, uy = self.to_player(world, e)
            pts += [(p.x - uy * 44, p.y + ux * 44), (p.x + uy * 44, p.y - ux * 44)]
        yield from self.wait(e, 0.5, "CASTING",
                             lambda pr: [t_circle(x, y, 30, pr) for x, y in pts])
        for x, y in pts:
            world.enemy_glyph(e, x, y, 30, 0.8, 18)
        yield from self.wait(e, 0.7, "RECOVER")

    def pat_blink(self, world, e):
        dest = world.free_spot(e.collider, min_dist=150)
        yield from self.wait(e, 0.45, "BLINK",
                             lambda p: [t_ring(e.x, e.y, 14, p), t_circle(dest[0], dest[1], 12, p)])
        e.x, e.y = dest
        e.data["blink_cd"] = world.time + 4.0
        yield from self.wait(e, 0.4, "RECOVER")


class Skirmisher(PatternAI):
    """Fast. Two-lunge combo (three when elite); exposed if every lunge whiffs.
    Guard stance blocks frontal hits ('guard'), exposed when the guard drops."""
    keep = (50.0, 90.0)
    rest = (0.45, 0.9)
    OPEN_PATTERNS = {"combo", "guard"}

    def options(self, world, e, d, los):
        o = []
        if d < 140 and los:
            o.append(("combo", 3))
        if d < 110 and world.time >= e.data.get("guard_cd", 0.0):
            o.append(("guard", 2))
        return o

    def pat_combo(self, world, e):
        hits = 3 if e.elite else 2
        connected = False
        for i in range(hits):
            d, ux, uy = self.to_player(world, e)
            ang = math.atan2(uy, ux)
            length = clamp(d + 30, 60, 120)
            yield from self.wait(e, 0.5 if i == 0 else 0.4, "WINDUP",
                                 lambda p, a=ang, L=length: [t_line(e.x, e.y, a, L, e.hurt * 2, p)])
            hit = yield from self.lunge(world, e, ang, 340.0, length / 340.0,
                                        14 if i == 0 else 15, e.hurt + 6)
            connected = connected or hit
        if connected:
            yield from self.wait(e, 0.6, "RECOVER")
        else:
            yield from self.wait(e, 0.9, "OPEN", open_=True)

    def pat_guard(self, world, e):
        e.guard_half_angle = 70.0
        yield from self.wait(e, 1.4, "GUARD",
                             lambda p: [t_arc(e.x, e.y, 18, e.facing, 70, 1.0)], guard=True)
        e.data["guard_cd"] = world.time + 3.0
        yield from self.wait(e, 0.6, "OPEN", open_=True)        # guard drops

    def incoming(self, world, e, hit):
        if e.guard > 0 and self.frontal(e, hit):
            return "guard"
        return None


class Sentinel(PatternAI):
    """Slow-turning shield bearer: frontal guard except while exposed. Sweep in
    front (exposed afterwards); telegraphed pulse punishes lingering behind it."""
    turn = 1.8
    keep = (34.0, 50.0)
    rest = (0.6, 1.1)
    OPEN_PATTERNS = {"sweep"}

    def options(self, world, e, d, los):
        p = world.player
        behind = angle_diff(math.atan2(p.y - e.y, p.x - e.x), e.facing) > math.radians(100)
        o = []
        if d < 60 and behind:
            o.append(("pulse", 4))
        if d < 58 and not behind:
            o.append(("sweep", 3))
        return o

    def update(self, world, e, dt):
        super().update(world, e, dt)
        e.guard_half_angle = 60.0
        e.guard = 0.0 if e.opening > 0 else 1.0
        if e.status == "" and e.guard > 0:
            e.status = "GUARD"

    def pat_sweep(self, world, e):
        ang = e.facing
        yield from self.wait(e, 0.7, "WINDUP", lambda p: [t_arc(e.x, e.y, 44, ang, 60, p)])
        yield from self.swing(world, e, ang, 44, 60, 17, kb=180)
        yield from self.wait(e, 0.9, "OPEN", open_=True)

    def pat_pulse(self, world, e):
        r = 48
        power = 16 if e.elite else 12
        yield from self.wait(e, 0.6, "WINDUP", lambda p: [t_ring(e.x, e.y, r, p)])
        world.enemy_strike(e, "ring", r, power, life=0.1, knockback=260)
        yield from self.wait(e, 0.5, "RECOVER")

    def incoming(self, world, e, hit):
        if e.opening <= 0 and self.frontal(e, hit):
            return "guard"
        return None


class Wisp(PatternAI):
    """Archmage summon: weak, telegraphed single shot."""
    keep = (90.0, 150.0)
    rest = (1.0, 1.6)

    def options(self, world, e, d, los):
        return [("shot", 1)] if los and d < 220 else []

    def pat_shot(self, world, e):
        d, ux, uy = self.to_player(world, e)
        ang = math.atan2(uy, ux)
        yield from self.wait(e, 0.6, "WINDUP", lambda p: [t_line(e.x, e.y, ang, 80, 3, p)])
        p = world.player
        if world.los(e.x, e.y, p.x, p.y):
            world.enemy_bolt(e, ang, 150.0, 4.0, 10)
        yield from self.wait(e, 1.0, "RECOVER")


# ==========================================================================
# Bosses
# ==========================================================================
class Champion(PatternAI):
    """Divine Champion: player-scale rival. Telegraphed 3-hit combo (exposed if it
    whiffs), guard stance (blocks melee from the front, PARRIES magic from the
    front and counters), flank dashes; phase 2 adds a dash-through slash and
    shorter rests."""
    turn = 10.0
    keep = (55.0, 85.0)
    rest = (0.55, 0.95)
    rest2 = (0.3, 0.55)
    OPEN_PATTERNS = {"combo", "guard", "lunge"}

    def check_phase(self, world, e):
        if not self.phase2 and e.hp < e.max_hp * 0.5:
            self.phase2 = True
            e.state = "phase"
            self.gen = self.pat_phase(world, e)
            next(self.gen)
            return True
        return False

    def pat_phase(self, world, e):
        world.emit("boss_phase", enemy=e, phase=2)
        world.popup(e.x, e.y - 40, "The Champion presses the attack", C.HOSTILE, big=True, life=2.0)
        yield from self.wait(e, 0.9, "PHASE", lambda p: [t_ring(e.x, e.y, 30, p)])

    def options(self, world, e, d, los):
        o = []
        if d < 90:
            o += [("combo", 3), ("guard", 2), ("dash", 1)]
        elif d < 200:
            o += [("dash", 2), ("guard", 1)]
            if self.phase2 and los:
                o.append(("lunge", 3))
        elif self.phase2 and los:          # far: phase 2 closes with a dash-through
            o += [("lunge", 2), ("dash", 1)]
        return o                           # otherwise keep approaching

    def pat_combo(self, world, e):
        connected = False
        powers = (14, 14, 18)
        for i in range(3):
            d, ux, uy = self.to_player(world, e)
            ang = math.atan2(uy, ux)
            yield from self.wait(e, 0.45 if i == 0 else 0.4, "WINDUP",
                                 lambda p, a=ang: [t_arc(e.x, e.y, 40, a, 55, p)])
            world.move(e, math.cos(ang) * 16, math.sin(ang) * 16)
            hit = yield from self.swing(world, e, ang, 40, 55, powers[i])
            connected = connected or hit
        if connected:
            yield from self.wait(e, 0.55, "RECOVER")
        else:
            yield from self.wait(e, 1.0, "OPEN", open_=True)      # whiffed combo

    def pat_guard(self, world, e):
        e.guard_half_angle = 75.0
        self.parried_flag = False
        yield from self.wait(e, 1.6, "GUARD",
                             lambda p: [t_arc(e.x, e.y, 20, e.facing, 75, 1.0)], guard=True,
                             stop=lambda: self.parried_flag)
        if self.parried_flag:                                     # counter after a parry
            self.parried_flag = False
            d, ux, uy = self.to_player(world, e)
            ang = math.atan2(uy, ux)
            length = clamp(d + 20, 60, 140)
            yield from self.wait(e, 0.4, "COUNTER",
                                 lambda p: [t_line(e.x, e.y, ang, length, e.hurt * 2, p)])
            yield from self.lunge(world, e, ang, 460.0, length / 460.0, 18, e.hurt + 7, kb=200)
            yield from self.wait(e, 0.6, "RECOVER")
        else:
            yield from self.wait(e, 0.7, "OPEN", open_=True)      # guard recovers

    def pat_dash(self, world, e):
        d, ux, uy = self.to_player(world, e)
        s = world.rng.choice((-1, 1))
        dx, dy = norm(-uy * s + ux * 0.3, ux * s + uy * 0.3)
        el = 0.0
        while el < 0.25:
            el += self.dt
            world.move(e, dx * 380 * self.dt, dy * 380 * self.dt)
            e.status = "DASH"
            e.tele = []
            yield

    def pat_lunge(self, world, e):
        d, ux, uy = self.to_player(world, e)
        ang = math.atan2(uy, ux)
        length = clamp(d + 60, 80, 220)
        yield from self.wait(e, 0.5, "WINDUP",
                             lambda p: [t_line(e.x, e.y, ang, length, e.hurt * 2, p)])
        yield from self.lunge(world, e, ang, 520.0, length / 520.0, 20, e.hurt + 7, kb=200)
        yield from self.wait(e, 0.8, "OPEN", open_=True)          # exposed after dashing through

    def incoming(self, world, e, hit):
        if e.guard > 0 and self.frontal(e, hit):
            if hit.get("form") == "Ranged":
                self.parried_flag = True
                return "parry"
            return "guard"
        return None


class Colossus(PatternAI):
    """Large, slow. Wide pulses (exposed afterwards), telegraphed area-denial
    zones, radial bolt bursts with gaps, a leap that lands on a marked spot
    (exposed afterwards). Phase 2 at 50%: double pulse, more zones/bolts."""
    turn = 2.0
    keep = (60.0, 110.0)
    rest = (0.8, 1.3)
    rest2 = (0.5, 0.9)
    OPEN_PATTERNS = {"pulse", "leap"}

    def check_phase(self, world, e):
        if not self.phase2 and e.hp < e.max_hp * 0.5:
            self.phase2 = True
            e.state = "phase"
            self.gen = self.pat_phase(world, e)
            next(self.gen)
            return True
        return False

    def pat_phase(self, world, e):
        world.emit("boss_phase", enemy=e, phase=2)
        world.popup(e.x, e.y - 50, "The Colossus awakens fully", C.HOSTILE, big=True, life=2.0)
        yield from self.wait(e, 1.2, "PHASE", lambda p: [t_ring(e.x, e.y, 100, p)])

    def options(self, world, e, d, los):
        if d < 100:
            return [("pulse", 3), ("zones", 1), ("leap", 1)]
        o = [("zones", 2), ("leap", 2)]
        if los:
            o.append(("burst", 2))
        return o

    def pat_pulse(self, world, e):
        r = 84.0
        yield from self.wait(e, 1.0, "WINDUP", lambda p: [t_ring(e.x, e.y, r, p)])
        world.enemy_strike(e, "ring", r, 20, life=0.12, knockback=260)
        world.shake = max(world.shake, 5.0)
        if self.phase2:
            r2 = r * 1.45
            yield from self.wait(e, 0.6, "WINDUP", lambda p: [t_ring(e.x, e.y, r2, p)])
            world.enemy_strike(e, "ring", r2, 14, life=0.12, knockback=220)
        yield from self.wait(e, 1.3, "OPEN", open_=True)

    def pat_zones(self, world, e):
        p = world.player
        n = 5 if self.phase2 else 3
        ax, ay, aw, ah = C.ARENA
        pts = [(p.x, p.y)]
        for _ in range(n - 1):
            a = world.rng.uniform(0, math.tau)
            r = world.rng.uniform(40, 90)
            pts.append((clamp(p.x + math.cos(a) * r, ax + 26, ax + aw - 26),
                        clamp(p.y + math.sin(a) * r, ay + 26, ay + ah - 26)))
        yield from self.wait(e, 0.8, "CASTING",
                             lambda pr: [t_circle(x, y, 26, pr) for x, y in pts])
        for x, y in pts:
            world.enemy_field(e, "zone", x, y, x, y, 26, 10, life=3.5, interval=0.7)
        yield from self.wait(e, 0.6, "RECOVER")

    def pat_burst(self, world, e):
        n = 16 if self.phase2 else 12
        base = world.rng.uniform(0, math.tau)
        angs = [base + math.tau * k / n for k in range(n)]
        yield from self.wait(e, 0.9, "WINDUP",
                             lambda p: [t_ring(e.x, e.y, 30, p)] +
                             [t_line(e.x, e.y, a, 40, 3, p) for a in angs])
        for a in angs:
            world.enemy_bolt(e, a, 135.0, 5.0, 12)
        yield from self.wait(e, 0.9, "RECOVER")

    def pat_leap(self, world, e):
        p = world.player
        tx, ty = world.free_spot(e.collider, min_dist=0.0, near=(p.x, p.y), spread=30.0)
        r = 58.0
        yield from self.wait(e, 0.9, "WINDUP", lambda pr: [t_circle(tx, ty, r, pr)])
        sx, sy = e.x, e.y
        el = 0.0
        while el < 0.55:
            el = min(0.55, el + self.dt)
            k = el / 0.55
            e.x, e.y = sx + (tx - sx) * k, sy + (ty - sy) * k
            e.status = "LEAP"
            e.tele = [t_circle(tx, ty, r, 1.0)]
            yield
        world.enemy_strike(e, "ring", r, 22, life=0.12, knockback=280)
        world.shake = max(world.shake, 6.0)
        yield from self.wait(e, 1.4, "OPEN", open_=True)


class Archmage(PatternAI):
    """Summoner wizard. Bolt fans (exposed while casting), rune grids with safe
    gaps (exposed afterwards), summons at most 2 wisps (exposed while summoning),
    telegraphed teleports. Phase 2: wider fans, denser grids, shorter rests."""
    keep = (130.0, 200.0)
    rest = (0.6, 1.0)
    rest2 = (0.4, 0.7)
    OPEN_PATTERNS = {"fan", "grid", "summon"}
    MAX_SUMMONS = 2

    def check_phase(self, world, e):
        if not self.phase2 and e.hp < e.max_hp * 0.5:
            self.phase2 = True
            world.emit("boss_phase", enemy=e, phase=2)
            world.popup(e.x, e.y - 40, "The Archmage unbinds its tome", C.HOSTILE, big=True,
                        life=2.0)
        return False

    @staticmethod
    def summons(world, e):
        return [o for o in world.enemies if o.summoned_by == e.id and o.hp > 0]

    def options(self, world, e, d, los):
        o = []
        if d < 70 and world.time >= e.data.get("tp_cd", 0.0):
            o.append(("teleport", 5))
        if los:
            o += [("fan", 3), ("grid", 2)]
        elif world.time >= e.data.get("tp_cd", 0.0):
            o.append(("teleport", 2))
        if len(self.summons(world, e)) < self.MAX_SUMMONS and \
                world.time >= e.data.get("summon_cd", 3.0):
            o.append(("summon", 2))
        return o

    def pat_fan(self, world, e):
        d, ux, uy = self.to_player(world, e)
        base = math.atan2(uy, ux)
        n = 7 if self.phase2 else 5
        spread = math.radians(12)
        angs = [base + (k - (n - 1) / 2) * spread for k in range(n)]
        yield from self.wait(e, 0.75, "CASTING",
                             lambda p: [t_line(e.x, e.y, a, 90, 4, p) for a in angs], open_=True)
        p = world.player
        if world.los(e.x, e.y, p.x, p.y):
            for a in angs:
                world.enemy_bolt(e, a, 165.0, 5.0, 13)
        yield from self.wait(e, 0.7, "RECOVER")

    def pat_grid(self, world, e):
        p = world.player
        ax, ay, aw, ah = C.ARENA
        offs = [(0, 0), (52, 0), (-52, 0), (0, 52), (0, -52)]
        if self.phase2:
            offs += [(52, 52), (-52, -52), (52, -52), (-52, 52)]
        pts = [(clamp(p.x + ox, ax + 20, ax + aw - 20), clamp(p.y + oy, ay + 20, ay + ah - 20))
               for ox, oy in offs]
        yield from self.wait(e, 0.6, "CASTING",
                             lambda pr: [t_circle(x, y, 24, pr) for x, y in pts])
        for x, y in pts:
            world.enemy_glyph(e, x, y, 24, 0.8, 16)
        yield from self.wait(e, 0.8, "OPEN", open_=True)

    def pat_summon(self, world, e):
        count = self.MAX_SUMMONS - len(self.summons(world, e))
        spots = [world.free_spot(7, min_dist=100.0, near=(e.x, e.y), spread=60.0)
                 for _ in range(max(0, count))]
        yield from self.wait(e, 1.0, "CASTING",
                             lambda pr: [t_ring(x, y, 12, pr) for x, y in spots], open_=True)
        for x, y in spots:
            if len(self.summons(world, e)) >= self.MAX_SUMMONS:
                break
            world.spawn_enemy("wisp", world.rng.choice(list(Element)), x, y, summoned_by=e)
        e.data["summon_cd"] = world.time + 9.0
        yield from self.wait(e, 0.6, "RECOVER")

    def pat_teleport(self, world, e):
        dest = world.free_spot(e.collider, min_dist=160.0)
        yield from self.wait(e, 0.5, "BLINK",
                             lambda p: [t_ring(e.x, e.y, 16, p), t_circle(dest[0], dest[1], 14, p)])
        e.x, e.y = dest
        e.data["tp_cd"] = world.time + 4.0
        yield from self.wait(e, 0.3, "RECOVER")


# ==========================================================================
# Data, factory and rosters
# ==========================================================================
ARCHETYPES: dict[str, dict] = {
    "dummy": dict(name="Training Effigy", hp=400, speed=0, collider=9, hurt=11, poise=999,
                  gold=0, behavior=Dummy, look=dict(shape="post", size=11), boss=False,
                  fragment="", desc="Does not fight back."),
    "brute": dict(name="Bulwark", hp=130, speed=50, collider=10, hurt=12, poise=60,
                  gold=C.GOLD_PER_FOE, behavior=Brute, look=dict(shape="block", size=12),
                  boss=False, fragment="Bulwark Shard",
                  desc="Slow. Slam (exposed after) and a lane charge (exposed if it misses)."),
    "caster": dict(name="Scribe", hp=95, speed=70, collider=8, hurt=10, poise=30,
                   gold=C.GOLD_PER_FOE, behavior=Caster, look=dict(shape="kite", size=10),
                   boss=False, fragment="Scribe Ink",
                   desc="Keeps distance. Orb volley (exposed while casting), runes, blinks."),
    "skirmisher": dict(name="Shear", hp=105, speed=100, collider=8, hurt=10, poise=35,
                       gold=C.GOLD_PER_FOE, behavior=Skirmisher, look=dict(shape="chevron", size=10),
                       boss=False, fragment="Shear Fang",
                       desc="Fast lunge combos; frontal guard stance. Exposed after whiffs."),
    "sentinel": dict(name="Warden", hp=140, speed=45, collider=10, hurt=12, poise=80,
                     gold=C.GOLD_PER_FOE, behavior=Sentinel, look=dict(shape="sentinel", size=12),
                     boss=False, fragment="Warden Plate",
                     desc="Blocks from the front. Flank it; exposed after its sweep."),
    "wisp": dict(name="Wisp", hp=40, speed=80, collider=6, hurt=7, poise=15, gold=0,
                 behavior=Wisp, look=dict(shape="wisp", size=7), boss=False, fragment="",
                 desc="Summoned helper. Weak telegraphed shot."),
    "champion": dict(name="Divine Champion", hp=620, speed=120, collider=8, hurt=9, poise=120,
                     gold=0, behavior=Champion, look=dict(shape="knight", size=12), boss=True,
                     fragment="", desc="Nimble rival: combos, guard, parries magic, counters."),
    "colossus": dict(name="Colossus", hp=760, speed=34, collider=16, hurt=19, poise=260,
                     gold=0, behavior=Colossus, look=dict(shape="colossus", size=22), boss=True,
                     fragment="", desc="Huge: pulses, denial zones, bursts and a leap."),
    "archmage": dict(name="Archmage", hp=540, speed=60, collider=9, hurt=11, poise=90,
                     gold=0, behavior=Archmage, look=dict(shape="mage", size=12), boss=True,
                     fragment="", desc="Summoner: bolt fans, rune grids, wisps, teleports."),
}

RELIC_OF = {"champion": "relic_champion", "archmage": "relic_archmage",
            "colossus": "relic_colossus"}

ORDINARY = {1: ("brute", "caster", "skirmisher"),
            2: ("brute", "caster", "skirmisher", "sentinel")}


def make_enemy(kind: str, affinity: Element, rng: random.Random, elite: bool = False) -> Enemy:
    a = ARCHETYPES[kind]
    hp = a["hp"] * (1.5 if elite else 1.0)
    e = Enemy(0.0, 0.0, a["collider"] * (1.15 if elite else 1.0), a["hurt"] * (1.15 if elite else 1.0),
              kind=kind, name=("Elite " if elite else "") + a["name"], affinity=affinity, hp=hp,
              max_hp=hp, speed=a["speed"], poise=a["poise"] * (1.3 if elite else 1),
              max_poise=a["poise"] * (1.3 if elite else 1), elite=elite, boss=a["boss"],
              ai=a["behavior"](), look=dict(a["look"]),
              gold=a["gold"] * (2 if elite else 1), fragment=a["fragment"] if elite else "")
    e.timer = rng.uniform(0.3, 0.8)
    if a["boss"]:
        e.spawn_timer = 1.4
        e.knockback_immune = True
        e.timer = rng.uniform(0.6, 1.0)
    return e


def _wave(kinds, rng: random.Random) -> list[tuple]:
    affs = list(Element)
    rng.shuffle(affs)
    return [(k, affs[i % len(affs)], False) for i, k in enumerate(kinds)]


def room_roster(floor: int, room: int, elite: bool, rng: random.Random) -> list[list[tuple]]:
    """2-3 mixed-role enemies per wave, at most 2 waves; floor 2 is harder.
    Rooms flagged elite contain exactly one elite (in the last wave)."""
    pool = list(ORDINARY[1 if floor <= 1 else 2])
    rng.shuffle(pool)
    if floor <= 1:
        waves = [_wave(pool[:2], rng)]
        if elite:
            waves.append(_wave([pool[2], pool[0]], rng))
    else:
        waves = [_wave(pool[:2], rng)]
        second = pool[2:4] if not elite else pool[2:4] + [pool[0]]
        waves.append(_wave(second[:3], rng))
    if elite:
        k, aff, _ = waves[-1][0]
        waves[-1][0] = (k, aff, True)
    return waves


def boss_for_floor(floor: int, rng: random.Random) -> str:
    if floor <= 1:
        return rng.choice(("champion", "archmage"))
    return "colossus"
