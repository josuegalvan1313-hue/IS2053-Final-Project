"""Shared, symmetric combat simulation for Prototype 0.3 (no pygame).

Every fighter — human-controlled or AI-controlled — is driven ONLY by a
`Command` per fixed step through `Arena.step`. Eligibility, timing, hits,
guard, parry, dash and damage use the same code for both sides; there are no
player-only or enemy-only systems.

Key rules (COMBAT_V03.md; numbers in config.py / equipment.py):
  * Weapons (Scissors): stage sequences gated by windup/active/recovery; a
    press during the follow-up window (after CANCEL_POINT of recovery) plays
    the next stage; the last stage must finish its recovery. No generic
    weapon cooldown; combos are finite.
  * Guard (Rock): hold to guard the front. Blocked weapon hits drain the
    guard meter (no damage); an empty meter breaks the guard and exposes the
    defender. The first PARRY_WINDOW of raising the guard parries: a parried
    melee attacker is exposed. Re-raising within PARRY_COOLDOWN gives no parry.
  * Spells (Paper): casting windup (exposed: any damaging hit interrupts it and
    puts the spell on half cooldown), individual cooldowns. The bolt is
    guardable but chips 40% through; the glyph is unblockable but telegraphed.
  * Dash: invulnerable frames; allowed when idle, guarding or in recovery.
  * Any damaging hit interrupts windups (hitstun). No damage depends on the
    target's discipline.
  * Cancellation is centralised in `Arena.cancel` and always clears the
    action, its live swing, the combo window and buffered presses.
"""
from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, field

from . import config as C
from .equipment import Loadout, Spell, Stage
from .geometry import (Rect, angle_diff, circle_rect_overlap, circles_overlap, clamp, norm,
                       push_circle_out, segment_hits_rect)

_ids = itertools.count(1)


# ==========================================================================
# Commands and events
# ==========================================================================
@dataclass
class Command:
    """What a controller wants this step. Presses are edges; guard is held."""
    move: tuple[float, float] = (0.0, 0.0)
    aim: tuple[float, float] | None = None      # world point; None keeps current facing
    attack: bool = False
    guard: bool = False
    spell: tuple[bool, bool] = (False, False)
    dash: bool = False


@dataclass
class Event:
    kind: str
    data: dict

    def __getitem__(self, k):
        return self.data[k]

    def get(self, k, default=None):
        return self.data.get(k, default)


# ==========================================================================
# Fighters and actions
# ==========================================================================
@dataclass
class Action:
    kind: str                     # weapon | spell
    name: str
    phase: str = "windup"         # windup | active | recovery
    t: float = 0.0
    stage_index: int = 0
    stage: Stage | None = None
    spell_index: int | None = None
    spell: Spell | None = None
    angle: float = 0.0
    aim: tuple = (0.0, 0.0)
    swing: object = None          # live Swing effect while active
    hit_any: bool = False
    extra_recovery: float = 0.0   # whiff penalty (V0.3.1)

    @property
    def duration(self) -> float:
        if self.kind == "weapon":
            return {"windup": self.stage.windup, "active": self.stage.active,
                    "recovery": self.stage.recovery + self.extra_recovery}[self.phase]
        return {"windup": self.spell.windup, "active": 0.0,
                "recovery": self.spell.recovery}[self.phase]


@dataclass
class Fighter:
    fid: int
    team: int
    name: str
    loadout: Loadout
    x: float
    y: float
    collider: float = C.COLLIDER_R
    hurt: float = C.HURT_R
    hp: float = C.HP
    max_hp: float = C.HP
    facing: float = 0.0
    aim: tuple = (0.0, 0.0)
    action: Action | None = None
    guarding: bool = False
    guard_meter: float = C.GUARD_MAX
    guard_time: float = 0.0       # time since the guard was raised
    parry_timer: float = 0.0      # parry window left
    parry_cd: float = 0.0
    guard_hold: float = 0.0       # minimum time a raised guard stays up (tap support)
    guard_idle: float = 99.0      # time since last guard use/block (for regen)
    stagger: float = 0.0          # exposed: cannot act
    stagger_reason: str = ""
    hitstun: float = 0.0
    dash_time: float = 0.0
    dash_cd: float = 0.0
    dash_dir: tuple = (1.0, 0.0)
    iframes: float = 0.0
    buffer: tuple | None = None   # ("attack" | "spell0" | "spell1", time_left)
    dash_buffer: float = 0.0
    combo_next: int = 0           # next weapon stage index inside the follow-up window
    combo_window: float = 0.0
    spell_cd: list = field(default_factory=lambda: [0.0, 0.0])
    kx: float = 0.0
    ky: float = 0.0
    flash: float = 0.0
    ko: bool = False
    stats: dict = field(default_factory=lambda: dict(
        damage=0.0, hits=0, blocks=0, parries=0, guard_breaks=0, interrupts=0, dodges=0,
        casts=0, whiffs=0, attacks=0, dashes=0, taken=0.0))

    @property
    def state(self) -> str:
        if self.ko:
            return "ko"
        if self.stagger > 0:
            return "stagger"
        if self.hitstun > 0:
            return "hitstun"
        if self.dash_time > 0:
            return "dash"
        if self.action is not None:
            return f"{self.action.kind}:{self.action.phase}"
        if self.guarding:
            return "guard"
        return "idle"

    @property
    def exposed(self) -> bool:
        return self.stagger > 0

    @property
    def can_act(self) -> bool:
        return not self.ko and self.stagger <= 0 and self.hitstun <= 0 and self.dash_time <= 0


# ==========================================================================
# Effects (always owned, always finite)
# ==========================================================================
@dataclass
class Swing:
    owner: Fighter
    stage: Stage
    angle: float
    life: float
    x: float = 0.0
    y: float = 0.0
    hit_ids: set = field(default_factory=set)
    ended: bool = False
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def team(self) -> int:
        return self.owner.team


@dataclass
class Bolt:
    owner: Fighter
    spell: Spell
    x: float
    y: float
    vx: float
    vy: float
    life: float
    dead: bool = False
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def team(self) -> int:
        return self.owner.team


@dataclass
class Glyph:
    owner: Fighter
    spell: Spell
    x: float
    y: float
    delay: float
    fired: bool = False
    life: float = 0.25            # visual time after firing
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def team(self) -> int:
        return self.owner.team


# ==========================================================================
# Read-only views for AI controllers (what a human could see on screen)
# ==========================================================================
@dataclass(frozen=True)
class FighterView:
    fid: int
    team: int
    x: float
    y: float
    facing: float
    hp: float
    max_hp: float
    guard_meter: float
    guarding: bool
    parrying: bool                # visible parry flash while the window is open
    state: str
    action_kind: str | None
    action_name: str | None
    phase: str | None
    phase_time: float             # time spent in the current phase
    phase_total: float
    stage_index: int
    reach: float                  # reach of the visible/next weapon stage
    weapon: str
    spell_ready: tuple            # (bool, bool) visible cooldown state
    dash_ready: bool
    exposed: bool


@dataclass(frozen=True)
class EffectView:
    kind: str                     # swing | bolt | glyph
    team: int
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    time_left: float              # glyph: time until it fires
    unblockable: bool


@dataclass(frozen=True)
class ArenaView:
    time: float
    me: FighterView
    foes: tuple
    effects: tuple
    pillars: tuple
    bounds: tuple


# ==========================================================================
# Arena
# ==========================================================================
def default_pillars() -> list[Rect]:
    return [Rect(288, 112, 32, 32), Rect(320, 224, 32, 32)]


class Arena:
    """A one-room duel. `reset()` rebuilds every fighter and clears all effects."""

    def __init__(self, loadouts: tuple[Loadout, Loadout], seed: int = 0, pillars: bool = True,
                 names: tuple[str, str] = ("Player", "Rival")):
        self.seed = seed
        self.loadouts = loadouts
        self.names = names
        self.use_pillars = pillars
        self.reset()

    # ------------------------------------------------------------ lifecycle
    def reset(self) -> None:
        self.rng = random.Random(self.seed)
        ax, ay, aw, ah = C.ARENA
        cy = ay + ah / 2
        self.fighters = [
            Fighter(0, 0, self.names[0], self.loadouts[0], ax + 90, cy, facing=0.0,
                    aim=(ax + aw, cy)),
            Fighter(1, 1, self.names[1], self.loadouts[1], ax + aw - 90, cy, facing=math.pi,
                    aim=(ax, cy)),
        ]
        self.walls = [Rect(0, 0, C.LOGICAL_W, C.HUD_H), Rect(0, 0, C.WALL, C.LOGICAL_H),
                      Rect(0, C.LOGICAL_H - C.WALL, C.LOGICAL_W, C.WALL),
                      Rect(C.LOGICAL_W - C.WALL, 0, C.WALL, C.LOGICAL_H)]
        self.pillars = default_pillars() if self.use_pillars else []
        self.swings: list[Swing] = []
        self.bolts: list[Bolt] = []
        self.glyphs: list[Glyph] = []
        self.events: list[Event] = []
        self.time = 0.0
        self.winner: int | None = None
        self.shake = 0.0

    @property
    def done(self) -> bool:
        return self.winner is not None

    @property
    def solids(self) -> list[Rect]:
        return self.walls + self.pillars

    @property
    def effects(self) -> list:
        return self.swings + self.bolts + self.glyphs

    def emit(self, kind: str, /, **data) -> Event:
        ev = Event(kind, data)
        self.events.append(ev)
        return ev

    def drain_events(self) -> list[Event]:
        evs, self.events = self.events, []
        return evs

    def other(self, f: Fighter) -> Fighter:
        return self.fighters[1 - f.fid]

    def los(self, x0, y0, x1, y1) -> bool:
        return not any(segment_hits_rect(x0, y0, x1, y1, r) for r in self.pillars)

    # ------------------------------------------------------------ step
    def step(self, dt: float, commands: dict[int, Command]) -> None:
        """Advance one fixed step. `commands` maps fighter id -> Command."""
        if self.done:
            return
        self.time += dt
        self.shake = max(0.0, self.shake - 30 * dt)
        for f in self.fighters:
            self._update_fighter(f, commands.get(f.fid) or Command(), dt)
        self._separate()
        self._update_effects(dt)
        alive = [f for f in self.fighters if not f.ko]
        if len(alive) <= 1:
            self.winner = alive[0].fid if alive else -1
            self.emit("round_over", winner=self.winner)

    # ------------------------------------------------------------ fighters
    def _update_fighter(self, f: Fighter, cmd: Command, dt: float) -> None:
        if f.ko:
            return
        for name in ("dash_cd", "iframes", "parry_cd", "stagger", "hitstun", "flash",
                     "guard_hold"):
            setattr(f, name, max(0.0, getattr(f, name) - dt))
        f.parry_timer = max(0.0, f.parry_timer - dt)
        f.spell_cd = [max(0.0, c - dt) for c in f.spell_cd]
        if f.action is None and f.combo_window > 0:
            f.combo_window -= dt
            if f.combo_window <= 0:
                f.combo_next, f.combo_window = 0, 0.0
        # aim / facing (locked once a swing is active)
        if cmd.aim is not None:
            f.aim = cmd.aim
        self._turn(f, dt)
        # buffer edge presses (latest press wins)
        if cmd.attack:
            f.buffer = ("attack", C.BUFFER_TIME)
        for i, pressed in enumerate(cmd.spell):
            if pressed:
                f.buffer = (f"spell{i}", C.BUFFER_TIME)
        if cmd.dash:
            f.dash_buffer = C.BUFFER_TIME
        # exposed / stunned fighters cannot act (presses keep their short buffer)
        if f.stagger > 0 or f.hitstun > 0:
            self._set_guard(f, False)
            self._age_buffers(f, dt)
            self._move(f, 0.0, 0.0, dt)
            return
        # dash (highest priority)
        if f.dash_buffer > 0 and f.dash_time <= 0 and f.dash_cd <= 0 and self._can_dash(f):
            self._dash(f, cmd.move)
        if f.dash_time > 0:
            f.dash_time -= dt
            self._age_buffers(f, dt)
            self._move(f, f.dash_dir[0] * C.DASH_SPEED, f.dash_dir[1] * C.DASH_SPEED, dt)
            return
        # buffered attack / spell
        if f.buffer is not None:
            kind = f.buffer[0]
            started = self._try_attack(f) if kind == "attack" else self._try_cast(f, int(kind[-1]))
            if started:
                f.buffer = None
        # guard (held)
        held = cmd.guard or (f.guarding and f.guard_hold > 0)     # a tap still guards briefly
        want_guard = held and f.guard_meter > 0 and self._can_guard(f)
        if want_guard and f.action is not None:
            self.cancel(f, "guard", keep_buffer=True)     # guard cancels late recovery
        self._set_guard(f, want_guard)
        if f.guarding:
            f.guard_time += dt
            f.guard_idle = 0.0
        else:
            f.guard_idle += dt
            if f.guard_idle >= C.GUARD_REGEN_DELAY:
                f.guard_meter = min(C.GUARD_MAX, f.guard_meter + C.GUARD_REGEN * dt)
        self._age_buffers(f, dt)
        # action progression
        self._update_action(f, dt)
        # movement
        mx, my = cmd.move
        if math.hypot(mx, my) > 1.0:
            mx, my = norm(mx, my)
        mult = 1.0
        if f.action is not None:
            mult = C.MOVE_MULT["cast"] if f.action.kind == "spell" else C.MOVE_MULT[f.action.phase]
        elif f.guarding:
            mult = C.MOVE_MULT["guard"]
        self._move(f, mx * C.SPEED * mult, my * C.SPEED * mult, dt)

    def _turn(self, f: Fighter, dt: float) -> None:
        """Explicit facing rules (V0.3.1): idle turns freely; a weapon windup turns
        at most the stage's `track` rate; casting and a raised guard turn at a
        limited rate; active and recovery are locked to the committed angle."""
        a = f.action
        dx, dy = f.aim[0] - f.x, f.aim[1] - f.y
        if abs(dx) + abs(dy) < 1e-6:
            return
        want = math.atan2(dy, dx)
        if a is None:
            rate = C.GUARD_TURN_RATE if f.guarding else None
        elif a.phase == "windup":
            rate = a.stage.track if a.kind == "weapon" else C.CAST_TURN_RATE
        else:
            return
        if rate is None:
            f.facing = want
        else:
            delta = (want - f.facing + math.pi) % (2 * math.pi) - math.pi
            f.facing += clamp(delta, -rate * dt, rate * dt)
        if a is not None:
            a.angle = f.facing

    def _age_buffers(self, f: Fighter, dt: float) -> None:
        # A press made during a committed part of an action (windup, active or early
        # recovery) waits for that part to end instead of expiring: bounded by the
        # finite action, so presses neither stick nor disappear.
        # Review V3-R02: a press is held for the WHOLE current action (including the
        # final stage's full recovery) because it is executed the moment it becomes
        # eligible; the action is finite, so the hold is bounded by its end.
        holding = f.action is not None and f.stagger <= 0 and f.hitstun <= 0
        if f.buffer is not None and not holding:
            left = f.buffer[1] - dt
            f.buffer = (f.buffer[0], left) if left > 0 else None
        if f.dash_buffer > 0:
            f.dash_buffer = max(0.0, f.dash_buffer - dt)

    def _set_guard(self, f: Fighter, on: bool) -> None:
        if on and not f.guarding:
            f.guarding = True
            f.guard_time = 0.0
            f.guard_hold = C.GUARD_MIN_HOLD
            if f.parry_cd <= 0:
                f.parry_timer = f.loadout.shield.parry_window
                f.parry_cd = C.PARRY_COOLDOWN      # mashing the guard does not re-open parry
            self.emit("guard_up", fighter=f, parry=f.parry_timer > 0)
        elif not on and f.guarding:
            f.guarding = False
            f.parry_timer = 0.0
            f.guard_hold = 0.0

    # ---- eligibility (identical for every fighter) -----------------------
    def _in_late_recovery(self, f: Fighter) -> bool:
        a = f.action
        return a is not None and a.phase == "recovery" and a.t >= a.duration * C.CANCEL_POINT

    def _can_dash(self, f: Fighter) -> bool:
        return f.action is None or f.action.phase == "recovery"

    def _can_guard(self, f: Fighter) -> bool:
        return f.action is None or self._in_late_recovery(f)

    def can_attack(self, f: Fighter) -> bool:
        if not f.can_act:
            return False
        if f.action is None:
            return True
        a = f.action
        return (a.kind == "weapon" and self._in_late_recovery(f) and f.combo_window > 0
                and f.combo_next > 0)

    def can_cast(self, f: Fighter, i: int) -> bool:
        if not f.can_act or i >= len(f.loadout.spells) or f.spell_cd[i] > 0:
            return False
        return f.action is None or self._in_late_recovery(f)

    # ---- starting actions ------------------------------------------------
    def _try_attack(self, f: Fighter) -> bool:
        if not self.can_attack(f):
            return False
        w = f.loadout.weapon
        idx = f.combo_next if (f.combo_window > 0 and f.combo_next < len(w.stages)) else 0
        if f.action is not None:
            self.cancel(f, "chain", keep_combo=True)
        self._set_guard(f, False)
        st = w.stages[idx]
        f.action = Action("weapon", st.name, stage_index=idx, stage=st, angle=f.facing, aim=f.aim)
        f.combo_window = 0.0
        f.stats["attacks"] += 1
        self.emit("attack_start", fighter=f, stage=idx, name=st.name)
        return True

    def _try_cast(self, f: Fighter, i: int) -> bool:
        if not self.can_cast(f, i):
            return False
        if f.action is not None:
            self.cancel(f, "cast")
        self._set_guard(f, False)
        sp = f.loadout.spells[i]
        f.action = Action("spell", sp.name, spell_index=i, spell=sp, angle=f.facing, aim=f.aim)
        self.emit("cast_start", fighter=f, spell=sp)
        return True

    def _dash(self, f: Fighter, move) -> None:
        if f.action is not None:
            self.cancel(f, "dash")
        self._set_guard(f, False)
        d = norm(*move)
        if d == (0.0, 0.0):
            d = (math.cos(f.facing), math.sin(f.facing))
        f.dash_dir = d
        f.dash_time = C.DASH_TIME
        f.iframes = C.DASH_IFRAMES
        f.dash_cd = C.DASH_COOLDOWN
        f.dash_buffer = 0.0
        f.buffer = None
        f.combo_next, f.combo_window = 0, 0.0
        f.stats["dashes"] += 1
        self.emit("dash", fighter=f)

    def cancel(self, f: Fighter, reason: str, keep_combo: bool = False,
               keep_buffer: bool = False) -> None:
        """THE single cancellation path: clears the action, its live swing, the
        combo window and buffered presses (unless explicitly kept for a legal
        follow-up), so no pending state can leak (review R-09/R-11 lesson)."""
        a = f.action
        if a is not None:
            if a.swing is not None and a.swing in self.swings:
                self.swings.remove(a.swing)
            if a.kind == "spell" and a.phase == "windup" and reason in ("interrupt", "stagger"):
                f.spell_cd[a.spell_index] = a.spell.cooldown * C.INTERRUPT_COOLDOWN_FRACTION
            self.emit("action_cancel", fighter=f, action=a, reason=reason)
        f.action = None
        if not keep_combo:
            f.combo_next, f.combo_window = 0, 0.0
        if not keep_buffer:
            f.buffer = None
            f.dash_buffer = 0.0

    # ---- action progression ---------------------------------------------
    def _update_action(self, f: Fighter, dt: float) -> None:
        a = f.action
        if a is None:
            return
        a.t += dt
        if a.phase == "windup" and a.t >= a.duration:
            a.phase, a.t = "active", 0.0
            if a.kind == "weapon":
                sw = Swing(f, a.stage, a.angle, a.stage.active, f.x, f.y)
                a.swing = sw
                self.swings.append(sw)
                self.emit("swing", fighter=f, stage=a.stage_index)
            else:
                self._release_spell(f, a)
                a.phase, a.t = "recovery", 0.0
            return
        if a.phase == "active":
            st = a.stage
            if st.lunge:
                self._move(f, math.cos(a.angle) * st.lunge / st.active,
                           math.sin(a.angle) * st.lunge / st.active, dt, raw=True)
            if a.t >= a.duration:
                if a.swing is not None:
                    self._end_swing(a.swing)
                a.swing = None
                a.phase, a.t = "recovery", 0.0
                nxt = a.stage_index + 1
                if st.follow > 0 and nxt < len(f.loadout.weapon.stages):
                    f.combo_next, f.combo_window = nxt, st.follow
                else:
                    f.combo_next, f.combo_window = 0, 0.0   # finite combo: back to stage 1
            return
        if a.phase == "recovery" and a.t >= a.duration:
            f.action = None

    def _release_spell(self, f: Fighter, a: Action) -> None:
        sp = a.spell
        f.spell_cd[a.spell_index] = sp.cooldown
        f.stats["casts"] += 1
        # Aim at the cursor as it is NOW, not as it was when the cast began, and
        # keep the result on the line to the cursor: a spell that cannot reach
        # travels as far as it can in that direction rather than being pulled
        # off-axis by an independent per-axis clamp.
        dx, dy = f.aim[0] - f.x, f.aim[1] - f.y
        d = math.hypot(dx, dy)
        if d < 1e-6:
            ux, uy = math.cos(a.angle), math.sin(a.angle)
        else:
            ux, uy = dx / d, dy / d
        if sp.kind == "bolt":
            self.bolts.append(Bolt(f, sp, f.x + ux * 12, f.y + uy * 12, ux * sp.speed,
                                   uy * sp.speed, sp.life))
        else:
            ax, ay, aw, ah = C.ARENA
            reach = min(d, sp.range)
            for lo, hi, origin, u in ((ax + 10, ax + aw - 10, f.x, ux),
                                      (ay + 10, ay + ah - 10, f.y, uy)):
                if u > 1e-9:
                    reach = min(reach, (hi - origin) / u)
                elif u < -1e-9:
                    reach = min(reach, (lo - origin) / u)
            reach = max(0.0, reach)
            self.glyphs.append(Glyph(f, sp, f.x + ux * reach, f.y + uy * reach, sp.delay))
        self.emit("cast", fighter=f, spell=sp)

    # ------------------------------------------------------------ movement
    def _move(self, f: Fighter, vx: float, vy: float, dt: float, raw: bool = False) -> None:
        if not raw and (f.kx or f.ky):
            vx += f.kx
            vy += f.ky
            decay = max(0.0, 1 - C.KNOCKBACK_DECAY * dt)
            f.kx *= decay
            f.ky *= decay
            if abs(f.kx) + abs(f.ky) < 4:
                f.kx = f.ky = 0.0
        dx, dy = vx * dt, vy * dt
        steps = max(1, int(math.ceil(max(abs(dx), abs(dy)) / (f.collider * 0.5))))
        for _ in range(steps):
            f.x += dx / steps
            for r in self.solids:
                f.x, f.y = push_circle_out(f.x, f.y, f.collider, r)
            f.y += dy / steps
            for r in self.solids:
                f.x, f.y = push_circle_out(f.x, f.y, f.collider, r)

    def _separate(self) -> None:
        a, b = self.fighters
        if a.ko or b.ko or a.dash_time > 0 or b.dash_time > 0:
            return                                  # dashing passes through bodies
        dx, dy = b.x - a.x, b.y - a.y
        d = math.hypot(dx, dy)
        mind = a.collider + b.collider
        if d < mind:
            ux, uy = norm(dx, dy) if d > 1e-6 else (1.0, 0.0)
            push = (mind - d) / 2
            self._move(a, -ux * push / C.SIM_DT, -uy * push / C.SIM_DT, C.SIM_DT, raw=True)
            self._move(b, ux * push / C.SIM_DT, uy * push / C.SIM_DT, C.SIM_DT, raw=True)

    # ------------------------------------------------------------ hits
    def _frontal(self, defender: Fighter, sx: float, sy: float) -> bool:
        ang = math.atan2(sy - defender.y, sx - defender.x)
        return angle_diff(ang, defender.facing) <= math.radians(defender.loadout.shield.half_angle)

    def resolve_hit(self, attacker: Fighter, defender: Fighter, kind: str, damage: float,
                    guard_damage: float, sx: float, sy: float, chip: float = 0.0,
                    unblockable: bool = False, knockback: float = 0.0,
                    hitstun: float = C.HITSTUN) -> str:
        """Single damage pipeline for every actor and every source.
        Returns: dodged | parried | blocked | guard_break | hit | ko."""
        if defender.ko or attacker.team == defender.team:
            return "ignored"
        if defender.iframes > 0:
            defender.stats["dodges"] += 1
            self.emit("dodge", fighter=defender, source=attacker, kind=kind)
            return "dodged"
        if defender.guarding and not unblockable and self._frontal(defender, sx, sy):
            if defender.parry_timer > 0:
                defender.parry_timer = 0.0
                defender.stats["parries"] += 1
                self.emit("parry", fighter=defender, attacker=attacker, kind=kind)
                if kind == "weapon":
                    self.expose(attacker, C.PARRY_STAGGER, "parried")
                self.shake = max(self.shake, 3.0)
                return "parried"
            defender.guard_meter -= guard_damage
            defender.guard_idle = 0.0
            defender.stats["blocks"] += 1
            through = damage * chip
            if through > 0:
                self._damage(attacker, defender, through, kind, interrupt=False)
            self.emit("block", fighter=defender, attacker=attacker, kind=kind,
                      guard_damage=guard_damage, chip=through)
            if defender.guard_meter <= 0:
                defender.guard_meter = 0.0
                defender.stats["guard_breaks"] += 1
                self.emit("guard_break", fighter=defender, attacker=attacker)
                self.expose(defender, C.GUARD_BREAK_STAGGER, "guard broken")
                self.shake = max(self.shake, 4.0)
                return "guard_break"
            return "ko" if defender.ko else "blocked"
        self._damage(attacker, defender, damage, kind, interrupt=True, sx=sx, sy=sy,
                     knockback=knockback, hitstun=hitstun)
        return "ko" if defender.ko else "hit"

    def _damage(self, attacker: Fighter, defender: Fighter, amount: float, kind: str,
                interrupt: bool, sx: float = 0.0, sy: float = 0.0, knockback: float = 0.0,
                hitstun: float = C.HITSTUN):
        defender.hp -= amount
        defender.flash = 0.12
        defender.stats["taken"] += amount
        attacker.stats["damage"] += amount
        attacker.stats["hits"] += 1
        self.emit("hit", fighter=defender, attacker=attacker, kind=kind, damage=amount,
                  exposed=defender.exposed)
        a = defender.action
        if (interrupt and a is not None and a.kind == "weapon" and a.phase in ("windup", "active")
                and amount < a.stage.armor):
            interrupt = False                       # armoured heavy swing keeps going
            self.emit("armor", fighter=defender, attacker=attacker, damage=amount)
        if interrupt:
            if a is not None and a.phase == "windup":
                if a.kind == "spell":
                    attacker.stats["interrupts"] += 1
                    self.emit("interrupted", fighter=defender, attacker=attacker, spell=a.spell)
                self.cancel(defender, "interrupt")
            elif a is not None:
                self.cancel(defender, "hurt")
            self._set_guard(defender, False)
            defender.hitstun = max(defender.hitstun, hitstun) if defender.stagger <= 0 else 0
            if knockback:
                ux, uy = norm(defender.x - sx, defender.y - sy)
                defender.kx, defender.ky = ux * knockback, uy * knockback
            self.shake = max(self.shake, 2.0)
        if defender.hp <= 0:
            defender.hp = 0.0
            defender.ko = True
            self.cancel(defender, "ko")
            self._set_guard(defender, False)
            self.emit("ko", fighter=defender, attacker=attacker)

    def expose(self, f: Fighter, seconds: float, reason: str) -> None:
        """Stagger: cannot act, cannot guard; takes ordinary damage."""
        self.cancel(f, "stagger")
        self._set_guard(f, False)
        f.stagger = max(f.stagger, seconds)
        f.stagger_reason = reason
        self.emit("exposed", fighter=f, reason=reason, seconds=seconds)

    def _end_swing(self, sw: Swing) -> None:
        """The single place a swing ends naturally: counts a whiff (once) and adds the
        stage's whiff recovery to the owner's action (V0.3.1; also fixes V3 never
        counting whiffs)."""
        if sw.ended:
            return
        sw.ended = True
        if sw in self.swings:
            self.swings.remove(sw)
        o = sw.owner
        if not sw.hit_ids:
            o.stats["whiffs"] += 1
            a = o.action
            if a is not None and a.swing is sw and sw.stage.whiff_recovery:
                a.extra_recovery += sw.stage.whiff_recovery
            self.emit("whiff", fighter=o, stage=sw.stage.name)
        if o.action is not None and o.action.swing is sw:
            o.action.swing = None

    def _swing_hits(self, sw: Swing, t: Fighter) -> bool:
        dx, dy = t.x - sw.x, t.y - sw.y
        d = math.hypot(dx, dy)
        if d > sw.stage.reach + t.hurt:
            return False
        if d > t.hurt:
            slack = math.asin(min(1.0, t.hurt / d))
            if angle_diff(math.atan2(dy, dx), sw.angle) > math.radians(sw.stage.half_angle) + slack:
                return False
        return self.los(sw.x, sw.y, t.x, t.y)

    def _update_effects(self, dt: float) -> None:
        # Swings (review V3-R01): contacts are DETECTED for every live swing first,
        # from the same instant, and only then applied. Contacts made in the same
        # step therefore trade: both land even if one cancels or KOs the other's
        # owner (simultaneous lethal contacts are a draw). A swing removed in an
        # earlier step can never resolve. Parries still apply: a parried attacker
        # is exposed and its swing removed, but its contact had already been made.
        contacts = []
        for sw in self.swings:
            o = sw.owner
            sw.x, sw.y = o.x, o.y
            sw.life -= dt
            for t in self.fighters:
                if t.team == sw.team or t.fid in sw.hit_ids or t.ko:
                    continue
                if self._swing_hits(sw, t):
                    sw.hit_ids.add(t.fid)
                    contacts.append((sw, t, o.x, o.y))
        for sw, t, ox, oy in contacts:
            st = sw.stage
            self.resolve_hit(sw.owner, t, "weapon", st.damage, st.guard_damage, ox, oy,
                             knockback=st.knockback, hitstun=st.hitstun)
        for sw in list(self.swings):
            if sw.life <= 0:
                self._end_swing(sw)
        # bolts
        for b in self.bolts:
            if b.dead:
                continue
            b.life -= dt
            b.x += b.vx * dt
            b.y += b.vy * dt
            if b.life <= 0 or any(circle_rect_overlap(b.x, b.y, b.spell.radius * 0.6, r)
                                  for r in self.solids):
                b.dead = True
                continue
            for t in self.fighters:
                if t.team == b.team or t.ko:
                    continue
                if circles_overlap(b.x, b.y, b.spell.radius, t.x, t.y, t.hurt):
                    sp = b.spell
                    out = self.resolve_hit(b.owner, t, "bolt", sp.damage, sp.guard_damage,
                                           b.x - b.vx * 0.05, b.y - b.vy * 0.05, chip=sp.chip,
                                           knockback=60)
                    if out != "dodged":
                        b.dead = True
                        break
        self.bolts = [b for b in self.bolts if not b.dead]
        # delayed glyphs
        for g in self.glyphs:
            if not g.fired:
                g.delay -= dt
                if g.delay <= 0:
                    g.fired = True
                    self.emit("glyph_fire", owner=g.owner, x=g.x, y=g.y)
                    for t in self.fighters:
                        if t.team != g.team and not t.ko and circles_overlap(
                                g.x, g.y, g.spell.radius, t.x, t.y, t.hurt):
                            self.resolve_hit(g.owner, t, "glyph", g.spell.damage, 0.0, g.x, g.y,
                                             unblockable=g.spell.unblockable, knockback=120)
            else:
                g.life -= dt
        self.glyphs = [g for g in self.glyphs if not (g.fired and g.life <= 0)]

    # ------------------------------------------------------------ views for AI
    def _fview(self, f: Fighter) -> FighterView:
        a = f.action
        w = f.loadout.weapon
        if a is not None and a.kind == "weapon":
            reach = a.stage.reach
        else:
            nxt = f.combo_next if f.combo_window > 0 else 0
            reach = w.stages[nxt].reach
        return FighterView(
            f.fid, f.team, f.x, f.y, f.facing, f.hp, f.max_hp, f.guard_meter, f.guarding,
            f.parry_timer > 0, f.state, a.kind if a else None, a.name if a else None,
            a.phase if a else None, a.t if a else 0.0, a.duration if a else 0.0,
            a.stage_index if a else 0, reach, w.name,
            tuple(c <= 0 for c in f.spell_cd), f.dash_cd <= 0, f.exposed)

    def view(self, fid: int) -> ArenaView:
        """What fighter `fid` may know: positions, visible states, effects. It does
        not include anyone's Command, buffer or future input."""
        me = self.fighters[fid]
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
                         tuple(effects), tuple(self.pillars), C.ARENA)
