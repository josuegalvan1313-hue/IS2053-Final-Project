"""Campaign world simulation (V1, no pygame).

`WorldArena` is a subclass of the V3.1 `Arena`: the same fixed step, action
timing, eligibility, cancellation and single damage pipeline drive the player
and every rival. It adds only what the campaign needs:

  * data-driven world bounds and obstacle rectangles instead of the 640x360 room;
  * one player fighter during exploration, plus ONE active rival per encounter;
  * an encounter seal (four wall rectangles around the zone);
  * bounded, owned, finite effects built on the shared Bolt / Glyph effects:
    Boulder Wall barriers, spectral servants (Echo Necromancy, Scribe echoes),
    Veyra script anchors and one-hit wards;
  * event hooks (runes, relics, covenants) that read the step's events and emit
    at most one bounded effect each; hook-made effects never trigger hooks;
  * `BossDirector`: generic HP-threshold phases (each fires once, in order, no
    heal reset) plus the guardian identity hooks (tank floor pulse, mage echoes,
    duelist sequence change).

Nothing here is immune to anything; every hit goes through `resolve_hit`.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from . import config as C
from . import gear
from .geometry import Rect, circle_rect_overlap, clamp, norm, segment_hits_rect
from .sim import Arena, ArenaView, Bolt, Command, EffectView, Fighter, Glyph

WALL_T = 16.0
WARD_TIME = 3.0
MAX_ANCHORS = 2


@dataclass
class Barrier:
    owner: Fighter
    rect: Rect
    life: float
    echo: bool = False           # Echo Wall rune: leaves a rune circle on natural expiry

    @property
    def team(self) -> int:
        return self.owner.team


@dataclass
class Servant:
    owner: Fighter
    x: float
    y: float
    life: float
    tell: float                  # visible appearance time before the first orb
    shots: int
    interval: float = 0.6
    next_shot: float = 0.0
    max_life: float = 0.0
    kind: str = "servant"        # servant (player relic) | echo (Scribe)

    @property
    def team(self) -> int:
        return self.owner.team


@dataclass
class Anchor:
    x: float
    y: float
    life: float
    spell: str


def make_fighter(fid: int, team: int, name: str, loadout, x: float, y: float,
                 hp: float = C.HP, collider: float = C.COLLIDER_R,
                 hurt: float = C.HURT_R) -> Fighter:
    f = Fighter(fid, team, name, loadout, x, y, collider=collider, hurt=hurt, hp=hp, max_hp=hp)
    f.spell_cd = [0.0, 0.0, 0.0]
    f.ward = 0.0
    f.resolve = 0
    f.flow = 0
    return f


class WorldArena(Arena):
    def __init__(self, size, obstacles, player: Fighter, seed: int = 0,
                 covenant: tuple[str, int] = ("unblessed", 0), protected=()):
        self.seed = seed
        self.rng = random.Random(seed)
        self.width, self.height = size
        w, h = self.width, self.height
        self.walls = [Rect(0, 0, w, WALL_T), Rect(0, h - WALL_T, w, WALL_T),
                      Rect(0, 0, WALL_T, h), Rect(w - WALL_T, 0, WALL_T, h)]
        self.obstacles = [Rect(*o) for o in obstacles]
        self.seal: list[Rect] = []
        self.zone: Rect | None = None
        self.fighters = [player]
        self.player = player
        self.covenant = covenant
        self.protected = list(protected)      # (x, y, r) spots a wall must not cover
        self.swings, self.bolts, self.glyphs = [], [], []
        self.barriers: list[Barrier] = []
        self.servants: list[Servant] = []
        self.anchors: list[Anchor] = []
        self.events = []
        self.time = 0.0
        self.winner = None
        self.shake = 0.0
        self.director: BossDirector | None = None
        self.hook_effects = set()           # ids of effects made by hooks (never re-trigger)

    # ------------------------------------------------------------ geometry
    @property
    def pillars(self) -> list[Rect]:
        return self.obstacles + [b.rect for b in self.barriers]

    @pillars.setter
    def pillars(self, value):              # Arena.reset compatibility (unused)
        self.obstacles = list(value)

    @property
    def solids(self) -> list[Rect]:
        return self.walls + self.seal + self.pillars

    @property
    def bounds(self) -> tuple:
        if self.zone is not None:
            z = self.zone
            return (z.x, z.y, z.w, z.h)
        return (WALL_T, WALL_T, self.width - 2 * WALL_T, self.height - 2 * WALL_T)

    def reset(self) -> None:               # the campaign never resets a world in place
        raise NotImplementedError

    # ------------------------------------------------------------ encounters
    @property
    def enemies(self) -> list[Fighter]:
        """Live hostile fighters in stable spawn order (PKG-002)."""
        return [f for f in self.fighters[1:] if not f.ko]

    @property
    def rival(self) -> Fighter | None:
        """Legacy 1v1 accessor: the first live enemy (the boss in boss encounters)."""
        en = self.enemies
        return en[0] if en else None

    def begin_encounter(self, rival: Fighter, zone) -> None:
        self.begin_group([rival], zone)

    def begin_group(self, rivals, zone) -> None:
        """Seal `zone` and start an encounter with one or more hostile fighters."""
        z = Rect(*zone)
        self.zone = z
        self.seal = [Rect(z.x - WALL_T, z.y - WALL_T, z.w + 2 * WALL_T, WALL_T),
                     Rect(z.x - WALL_T, z.bottom, z.w + 2 * WALL_T, WALL_T),
                     Rect(z.x - WALL_T, z.y, WALL_T, z.h), Rect(z.right, z.y, WALL_T, z.h)]
        p = self.player
        p.x = clamp(p.x, z.x + 14, z.right - 14)
        p.y = clamp(p.y, z.y + 14, z.bottom - 14)
        self.fighters = [p]
        self.next_fid = 1
        self.pending_spawns = 0
        self.clear_effects()
        self.winner = None
        for r in rivals:
            self.add_enemy(r)

    def add_enemy(self, f: Fighter) -> None:
        """Add one hostile fighter with a fresh, never reused fid."""
        f.fid = getattr(self, "next_fid", 1)
        self.next_fid = f.fid + 1
        self.fighters.append(f)

    def end_encounter(self) -> None:
        self.fighters = [self.player]
        self.seal, self.zone = [], None
        self.director = None
        self.clear_effects()
        self.winner = None
        p = self.player
        self.cancel(p, "encounter_end")
        self._set_guard(p, False)
        p.stagger = p.hitstun = 0.0
        p.kx = p.ky = 0.0

    def clear_effects(self, owner: Fighter | None = None) -> None:
        keep = (lambda e: e.owner is not owner) if owner is not None else (lambda e: False)
        self.swings = [s for s in self.swings if keep(s)]
        self.bolts = [b for b in self.bolts if keep(b)]
        self.glyphs = [g for g in self.glyphs if keep(g)]
        self.barriers = [b for b in self.barriers if keep(b)]
        self.servants = [s for s in self.servants if keep(s)]
        if owner is None or owner is self.player:
            self.anchors = []
        for f in self.fighters:
            if owner is None or f is owner:
                if f.action is not None and f.action.swing is not None:
                    f.action.swing = None

    # ------------------------------------------------------------ step
    def step(self, dt: float, commands: dict) -> None:
        if self.done:
            return
        n0 = len(self.events)
        self.time += dt
        self.shake = max(0.0, self.shake - 30 * dt)
        for f in self.fighters:
            f.ward = max(0.0, getattr(f, "ward", 0.0) - dt)
            self._update_fighter(f, commands.get(f.fid) or Command(), dt)
        self._separate()
        self._update_effects(dt)
        self._update_extras(dt)
        if self.director is not None:
            self.director.update(dt)
        self._hooks(self.events[n0:])
        if self.zone is not None or self.player.ko:
            self._retire_defeated()
            p = self.player
            if p.ko:
                self.winner = 1                   # any player KO is a defeat, even a trade
            elif not self.enemies and not getattr(self, "pending_spawns", 0):
                self.winner = 0
            if self.winner is not None:
                self.emit("round_over", winner=self.winner)

    def _retire_defeated(self) -> None:
        """Remove KO'd enemies after this step's contacts were applied, with every
        effect they still own (bolts, glyphs, barriers, servants)."""
        dead = [f for f in self.fighters[1:] if f.ko]
        for f in dead:
            self.clear_effects(owner=f)
        if dead:
            self.fighters = [f for f in self.fighters if f is self.player or not f.ko]

    def _separate(self) -> None:
        """Pairwise body separation of every live, non-dashing fighter (V3.1 rule)."""
        live = [f for f in self.fighters if not f.ko and f.dash_time <= 0]
        for i in range(len(live)):
            for j in range(i + 1, len(live)):
                a, b = live[i], live[j]
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy)
                mind = a.collider + b.collider
                if d < mind:
                    ux, uy = norm(dx, dy) if d > 1e-6 else (1.0, 0.0)
                    push = (mind - d) / 2
                    self._move(a, -ux * push / C.SIM_DT, -uy * push / C.SIM_DT, C.SIM_DT,
                               raw=True)
                    self._move(b, ux * push / C.SIM_DT, uy * push / C.SIM_DT, C.SIM_DT,
                               raw=True)

    def _update_effects(self, dt: float) -> None:
        before = {b.id: b for b in self.bolts}
        super()._update_effects(dt)
        alive = {b.id for b in self.bolts}
        # Kharos (wall): a barrier stopping a hostile bolt is a qualifying Rock event.
        for bid, b in before.items():
            if bid in alive or b.life <= 0:
                continue
            for w in self.barriers:
                if w.team != b.team and circle_rect_overlap(b.x, b.y, b.spell.radius + 2, w.rect):
                    self.emit("wall_block", fighter=w.owner, x=b.x, y=b.y)
                    break

    def _update_extras(self, dt: float) -> None:
        for w in list(self.barriers):
            w.life -= dt
            if w.life <= 0:
                self.barriers.remove(w)
                if w.echo:
                    r = w.rect
                    self._glyph(w.owner, gear.ECHO_RING, r.x + r.w / 2, r.y + r.h / 2)
                self.emit("wall_expire", fighter=w.owner)
        for s in list(self.servants):
            s.life -= dt
            s.tell -= dt
            s.next_shot -= dt
            if s.tell <= 0 and s.shots > 0 and s.next_shot <= 0:
                foes = [f for f in self.fighters if f.team != s.team and not f.ko]
                if foes:
                    t = min(foes, key=lambda f: math.hypot(f.x - s.x, f.y - s.y))
                    ux, uy = norm(t.x - s.x, t.y - s.y)
                    self._bolt(s.owner, gear.ECHO_ORB, s.x + ux * 8, s.y + uy * 8, ux, uy)
                    s.shots -= 1
                    s.next_shot = s.interval
            if s.life <= 0 or (s.shots <= 0 and s.next_shot <= -0.3):
                self.servants.remove(s)
        for a in list(self.anchors):
            a.life -= dt
            if a.life <= 0:
                self.anchors.remove(a)

    # ------------------------------------------------------------ wards
    def resolve_hit(self, attacker, defender, kind, damage, guard_damage, sx, sy, chip=0.0,
                    unblockable=False, knockback=0.0, hitstun=C.HITSTUN) -> str:
        if (not defender.ko and attacker.team != defender.team and defender.iframes <= 0
                and getattr(defender, "ward", 0.0) > 0):
            defender.ward = 0.0
            self.emit("ward_break", fighter=defender, attacker=attacker, kind=kind)
            return "warded"
        return super().resolve_hit(attacker, defender, kind, damage, guard_damage, sx, sy,
                                   chip=chip, unblockable=unblockable, knockback=knockback,
                                   hitstun=hitstun)

    def grant_ward(self, f: Fighter, seconds: float = WARD_TIME) -> None:
        if getattr(f, "ward", 0.0) <= 0:        # never stacks
            f.ward = seconds
            self.emit("ward", fighter=f)

    # ------------------------------------------------------------ capability checks
    def _can_guard(self, f: Fighter) -> bool:
        if not getattr(f.loadout, "can_guard", True):
            return False                        # wall / slingshot never guard or parry
        return super()._can_guard(f)

    # ------------------------------------------------------------ effect factories
    def _bolt(self, owner, spell, x, y, ux, uy):
        b = Bolt(owner, spell, x, y, ux * spell.speed, uy * spell.speed, spell.life)
        self.bolts.append(b)
        self.hook_effects.add(b.id)
        return b

    def _glyph(self, owner, spell, x, y):
        bx, by, bw, bh = self.bounds
        g = Glyph(owner, spell, clamp(x, bx + 8, bx + bw - 8), clamp(y, by + 8, by + bh - 8),
                  spell.delay)
        self.glyphs.append(g)
        return g

    def _release_spell(self, f: Fighter, a) -> None:
        sp = a.spell
        i = a.spell_index
        f.spell_cd[i] = sp.cooldown
        f.stats["casts"] += 1
        ang = a.angle
        cx, cy = math.cos(ang), math.sin(ang)
        k = sp.kind
        if k in ("bolt", "sling"):
            if k == "sling" and getattr(f.loadout, "runes", {}).get("sling") == "orbit_rune":
                for off in (-0.16, 0.16):        # Orbit Rune: a pair of small orbs instead
                    ux, uy = math.cos(ang + off), math.sin(ang + off)
                    self.bolts.append(Bolt(f, sp, f.x + ux * 12, f.y + uy * 12,
                                           ux * sp.speed, uy * sp.speed, sp.life))
            else:
                self.bolts.append(Bolt(f, sp, f.x + cx * 12, f.y + cy * 12, cx * sp.speed,
                                       cy * sp.speed, sp.life))
        elif k == "twin":
            for off in (-0.18, 0.18):
                ux, uy = math.cos(ang + off), math.sin(ang + off)
                self.bolts.append(Bolt(f, sp, f.x + ux * 12, f.y + uy * 12, ux * sp.speed,
                                       uy * sp.speed, sp.life))
        elif k == "glyph":
            tx, ty = a.aim
            dx, dy = tx - f.x, ty - f.y
            d = math.hypot(dx, dy)
            if d > sp.range:
                tx, ty = f.x + dx / d * sp.range, f.y + dy / d * sp.range
            self._glyph(f, sp, tx, ty)
        elif k == "ring":
            self._glyph(f, sp, f.x, f.y)
        elif k == "servant":
            self.servants = [s for s in self.servants if s.owner is not f]   # one per owner
            sx, sy = f.x + cx * 22, f.y + cy * 22
            if any(circle_rect_overlap(sx, sy, 6, r) for r in self.solids):
                sx, sy = f.x, f.y
            self.servants.append(Servant(f, sx, sy, sp.life, 0.45, 2, 0.55, 0.0, sp.life))
        elif k == "wall":
            if not self._place_wall(f, ang):
                f.spell_cd[i] = 0.0              # invalid placement: cooldown not spent
                f.stats["casts"] -= 1
                self.emit("wall_invalid", fighter=f)
                return
        self.emit("cast", fighter=f, spell=sp)

    def _place_wall(self, f: Fighter, ang: float) -> bool:
        cx, cy = math.cos(ang), math.sin(ang)
        px, py = f.x + cx * 30, f.y + cy * 30
        if abs(cx) >= abs(cy):
            r = Rect(px - 6, py - 26, 12, 52)
        else:
            r = Rect(px - 26, py - 6, 52, 12)
        bx, by, bw, bh = self.bounds
        if r.x < bx or r.y < by or r.right > bx + bw or r.bottom > by + bh:
            return False
        if any(circle_rect_overlap(t.x, t.y, t.collider + 2, r) for t in self.fighters):
            return False
        if any(_rects_overlap(r, s) for s in self.walls + self.seal + self.obstacles):
            return False
        if any(circle_rect_overlap(x, y, rad, r) for x, y, rad in self.protected):
            return False
        self.barriers = [b for b in self.barriers if b.owner is not f]       # one per owner
        echo = getattr(f.loadout, "runes", {}).get("wall") == "echo_wall"
        self.barriers.append(Barrier(f, r, gear.WALL.life, echo))
        return True

    # ------------------------------------------------------------ hooks
    def _hooks(self, events) -> None:
        p = self.player
        route, rank = self.covenant
        for ev in events:
            f = ev.get("fighter")
            k = ev.kind
            if f is None:
                continue
            lo = f.loadout
            runes = getattr(lo, "runes", {})
            if k == "swing":
                last = ev["stage"] == len(lo.weapon.stages) - 1
                a = f.action
                ang = a.angle if a is not None else f.facing
                ux, uy = math.cos(ang), math.sin(ang)
                reach = lo.weapon.stages[ev["stage"]].reach
                if last and f is p:
                    wid = getattr(lo, "weapon_id", "")
                    if runes.get(wid) == "crescent_rune":
                        self._bolt(f, gear.CRESCENT, f.x + ux * 14, f.y + uy * 14, ux, uy)
                    if runes.get(wid) == "aftershock_rune":
                        self._glyph(f, gear.AFTERSHOCK, f.x + ux * reach * 0.8,
                                    f.y + uy * reach * 0.8)
                    if wid == "champion_blade":
                        self._bolt(f, gear.ETHEREAL, f.x + ux * 16, f.y + uy * 16, ux, uy)
                if f is p and route == "kharos" and rank >= 1 and p.resolve > 0:
                    p.resolve = 0                 # Resolve spent on the next legal swing
                    self._glyph(f, gear.RESOLVE_PULSE, f.x + ux * reach * 0.7,
                                f.y + uy * reach * 0.7)
                    self.emit("resolve_spent", fighter=f)
                    if rank >= 2:
                        self.grant_ward(f, 2.0)
            elif k == "parry":
                if f is p and route == "kharos":
                    p.resolve = 1
                if f is p and route == "syth":
                    p.flow = 1
                rid = getattr(lo, "rock_id", "")
                if rid == "bastion_shield":
                    self.grant_ward(f)
                if runes.get(rid) == "mirror_rune":
                    ux, uy = norm(f.aim[0] - f.x, f.aim[1] - f.y)
                    if (ux, uy) == (0.0, 0.0):
                        ux, uy = math.cos(f.facing), math.sin(f.facing)
                    self._bolt(f, gear.MIRROR_PULSE, f.x + ux * 12, f.y + uy * 12, ux, uy)
            elif k == "block":
                if f is p and route == "kharos":
                    p.resolve = 1
            elif k == "dodge":
                if f is p and route == "kharos" and getattr(lo, "rock_id", "") == "sling":
                    p.resolve = 1
                if f is p and route == "syth":
                    p.flow = 1
            elif k == "wall_block":
                if f is p and route == "kharos":
                    p.resolve = 1
            elif k == "hit" and ev.get("kind") == "weapon":
                att = ev["attacker"]
                a = att.action
                if att is p and route == "syth" and a is not None and a.kind == "weapon" \
                        and a.stage_index == len(att.loadout.weapon.stages) - 1:
                    if p.flow > 0 and rank >= 1:
                        p.flow = 0
                        p.dash_cd = 0.0           # one optional directional step (dash input)
                        self.emit("flow_step", fighter=p)
                        if rank >= 2:
                            t = ev["fighter"]
                            self._glyph(p, gear.FLOW_ECHO, t.x, t.y)
                    else:
                        p.flow = 1                # a completed sequence builds Flow
            elif k == "cast" and f is p and route == "veyra":
                self._veyra(p, ev["spell"], rank)

    def _veyra(self, p: Fighter, spell, rank: int) -> None:
        sid = spell.key
        if sid in ("wall", "sling"):
            return
        a_x, a_y = p.aim
        if spell.kind in ("bolt", "twin", "servant"):
            a_x, a_y = p.x + math.cos(p.facing) * 40, p.y + math.sin(p.facing) * 40
        elif spell.kind == "ring":
            a_x, a_y = p.x, p.y
        distinct = [a for a in self.anchors if a.spell != sid]
        if rank >= 2 and len(self.anchors) >= 2 and distinct:
            for a in self.anchors[:2]:            # capped echoes consume the link
                self._glyph(p, gear.SCRIPT_ECHO, a.x, a.y)
            self.anchors = []
            self.emit("script_echo", fighter=p)
            return
        if rank == 0 and distinct:
            a = distinct[0]                       # next distinct spell sparks the anchor once
            foes = [f for f in self.fighters if f.team != p.team and not f.ko]
            if foes:
                ux, uy = norm(foes[0].x - a.x, foes[0].y - a.y)
                self._bolt(p, gear.ANCHOR_BOLT, a.x, a.y, ux, uy)
            self.anchors.remove(a)
            return
        cap = 1 if rank == 0 else MAX_ANCHORS
        if any(a.spell == sid for a in self.anchors):
            return
        if len(self.anchors) >= cap:
            self.anchors.pop(0)
        self.anchors.append(Anchor(a_x, a_y, 6.0, sid))

    # ------------------------------------------------------------ AI view
    def view(self, fid: int) -> ArenaView:
        me = next(f for f in self.fighters if f.fid == fid)
        effects = []
        for sw in self.swings:
            effects.append(EffectView("swing", sw.team, sw.x, sw.y, math.cos(sw.angle),
                                      math.sin(sw.angle), sw.stage.reach, sw.life, False))
        for b in self.bolts:
            effects.append(EffectView("bolt", b.team, b.x, b.y, b.vx, b.vy, b.spell.radius,
                                      b.life, b.spell.unblockable))
        for g in self.glyphs:
            if not g.fired:
                effects.append(EffectView("glyph", g.team, g.x, g.y, 0.0, 0.0, g.spell.radius,
                                          g.delay, g.spell.unblockable))
        return ArenaView(self.time, self._fview(me),
                         tuple(self._fview(f) for f in self.fighters if f.team != me.team),
                         tuple(effects), tuple(self.pillars), self.bounds)

    def _fview(self, f):
        v = super()._fview(f)
        if len(v.spell_ready) > 2:
            from dataclasses import replace
            v = replace(v, spell_ready=v.spell_ready[:2])
        return v

    def los(self, x0, y0, x1, y1) -> bool:
        return not any(segment_hits_rect(x0, y0, x1, y1, r) for r in self.pillars)


def _rects_overlap(a: Rect, b: Rect) -> bool:
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


# ==========================================================================
# Boss director: generic phases + guardian identity hooks
# ==========================================================================
class BossDirector:
    """Drives one boss fighter. Phases are HP-fraction thresholds that fire once each,
    in order, never reset HP, cancel the boss action and clear its old effects."""

    def __init__(self, world: WorldArena, boss: Fighter, enemy_id: str, data: dict,
                 controller):
        self.w = world
        self.boss = boss
        self.enemy_id = enemy_id
        self.data = data
        self.ctrl = controller
        self.kind = data.get("profile", {}).get("kind") or ("god" if "phases" in data else "")
        if "phases" in data:
            self.phases = [ph for ph in data["phases"]][1:]
            self.thresholds = [ph["start_hp_fraction"] for ph in self.phases]
        else:
            self.phases = [{"id": "phase2", "title": "Phase two"}]
            self.thresholds = [0.5]
        self.phase = 0                    # number of thresholds passed
        self.title = data["phases"][0]["title"] if "phases" in data else ""
        self.pulse_timer = 3.0
        self.echo_timer = 2.5

    def update(self, dt: float) -> None:
        b = self.boss
        if b.ko:
            return
        while self.phase < len(self.thresholds) and b.hp <= b.max_hp * self.thresholds[self.phase]:
            self._enter_phase(self.phase)
            self.phase += 1
        if self._pulse_on():
            self.pulse_timer -= dt
            pending = any(g.owner is b and g.spell is gear.FLOOR_PULSE and not g.fired
                          for g in self.w.glyphs)
            if self.pulse_timer <= 0 and not pending and b.action is None:
                p = self.w.player
                self.w._glyph(b, gear.FLOOR_PULSE, p.x, p.y)
                self.w.emit("floor_pulse", fighter=b)
                self.pulse_timer = 5.5
        cap = self._echo_cap()
        if cap:
            self.echo_timer -= dt
            mine = [s for s in self.w.servants if s.owner is b]
            if self.echo_timer <= 0 and len(mine) < cap:
                self._spawn_echo()
                self.echo_timer = 3.6

    def _pulse_on(self) -> bool:
        if self.kind == "tank":
            return self.phase >= 1
        return self.enemy_id == "god_kharos" and self.phase >= 2

    def _echo_cap(self) -> int:
        if self.kind == "mage":
            return 3 if self.phase >= 1 else 2
        if self.enemy_id == "god_veyra" and self.phase >= 1:
            return 2
        return 0

    def _spawn_echo(self) -> None:
        p, w = self.w.player, self.w
        bx, by, bw, bh = w.bounds
        for k in range(8):
            ang = w.rng.uniform(0, math.tau)
            x, y = p.x + math.cos(ang) * 110, p.y + math.sin(ang) * 110
            if not (bx + 16 < x < bx + bw - 16 and by + 16 < y < by + bh - 16):
                continue
            if any(circle_rect_overlap(x, y, 10, r) for r in w.solids):
                continue
            if math.hypot(x - p.x, y - p.y) < 70:
                continue
            w.servants.append(Servant(self.boss, x, y, 2.6, 0.9, 1, 0.6, 0.0, 2.6, "echo"))
            w.emit("echo_spawn", fighter=self.boss, x=x, y=y)
            return

    def _enter_phase(self, idx: int) -> None:
        b, w = self.boss, self.w
        ph = self.phases[idx]
        w.cancel(b, "phase")
        w._set_guard(b, False)
        w.clear_effects(owner=b)
        if "weapon" in ph:
            lo = b.loadout
            b.loadout = gear.build_loadout(ph["weapon"], lo.rock_id, lo.spell_ids)
        elif self.kind == "duelist":
            lo = b.loadout
            b.loadout = gear.CLoadout(weapon=gear.ILYAN_SEVERED, shield=lo.shield,
                                      spells=lo.spells, weapon_id="champion_blade",
                                      rock_id=lo.rock_id, spell_ids=lo.spell_ids)
        if "personality" in ph and self.ctrl is not None:
            from .rival import PERSONALITIES
            self.ctrl.personality = ph["personality"]
            self.ctrl.p = PERSONALITIES[ph["personality"]]
        self.title = ph.get("title", "")
        w.emit("phase", fighter=b, index=idx + 2, title=self.title)
