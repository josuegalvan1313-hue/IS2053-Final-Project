"""Headless room simulation for Prototype 0.2 (no pygame).

A `World` simulates ONE room: the player body, enemies, effects and pickups.
The expedition (`expedition.Run`) creates a World per room and carries the
persistent `Build` and HP between them.

Key contracts (other modules rely on these — see ARCHITECTURE.md):
  * Events: `world.emit(kind, **data)` appends an `Event` to `world.events`
    and calls hooks registered with `world.on(kind, fn)` synchronously.
    Mutable "request" events (`pre_action`, `pre_dash`) let covenant runtimes
    change what is about to happen. The app drains `world.events` per frame.
  * Activations: every player action creates an `Activation`; every effect it
    spawns (including fusion secondaries) carries it. Rejection penalties are
    resolved once per activation when all its effects have ended.
  * Enemy behaviours (enemies.py) implement `update / incoming / on_damaged /
    on_stagger / on_parried / on_death` and use the `enemy_*` spawn helpers.
  * Enemies publish telegraphs for the renderer in `enemy.tele` (list of
    dicts: shape ring|arc|line|circle, x, y, r, angle, half, length, progress).

  * Enemy visuals: `enemy.look = {"shape": S, "size": px}` with S one of
    post | block | kite | chevron | knight | colossus | mage | wisp | sentinel
    (the renderer falls back to a circle for unknown shapes).
  * Covenant visuals: `world.markers` is a list of dicts the renderer draws:
    {"shape": "circle"|"ring"|"line"|"text", "x", "y", ("x2", "y2" for line),
     "r", "element": Element|None, "label": str, "life": seconds (optional,
     auto-decremented; omit for markers the runtime rewrites every tick)}.
  * UI labels for enemy state: `enemy.status` ("", WINDUP, OPEN, GUARD,
    CASTING, RECOVER, STAGGER, ...); `enemy.opening > 0` means exposed.

Positions are FLOOR positions (feet). Each actor has a movement collider and
a separate hurtbox; visuals belong to the renderer only.
"""
from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, field

from . import config as C
from .rules import (Build, Element, Form, HitResult, Item, counter_element, reject_penalty,
                    resolve_hit, resolve_shield_layers)

_ids = itertools.count(1)


# ==========================================================================
# Geometry helpers
# ==========================================================================
def norm(x: float, y: float) -> tuple[float, float]:
    length = math.hypot(x, y)
    if length < 1e-9:
        return 0.0, 0.0
    return x / length, y / length


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.right and self.y <= py <= self.bottom


def circle_rect_overlap(cx: float, cy: float, r: float, rect: Rect) -> bool:
    qx = clamp(cx, rect.x, rect.right)
    qy = clamp(cy, rect.y, rect.bottom)
    return (cx - qx) ** 2 + (cy - qy) ** 2 < r * r


def push_circle_out(cx: float, cy: float, r: float, rect: Rect) -> tuple[float, float]:
    qx = clamp(cx, rect.x, rect.right)
    qy = clamp(cy, rect.y, rect.bottom)
    dx, dy = cx - qx, cy - qy
    d2 = dx * dx + dy * dy
    if d2 >= r * r:
        return cx, cy
    if d2 > 1e-12:
        d = math.sqrt(d2)
        return qx + dx / d * r, qy + dy / d * r
    pens = [(cx - rect.x, -1, 0), (rect.right - cx, 1, 0),
            (cy - rect.y, 0, -1), (rect.bottom - cy, 0, 1)]
    pen, sx, sy = min(pens)
    return cx + sx * (pen + r), cy + sy * (pen + r)


def circles_overlap(ax, ay, ar, bx, by, br) -> bool:
    return (ax - bx) ** 2 + (ay - by) ** 2 < (ar + br) ** 2


def segment_hits_rect(x0, y0, x1, y1, rect: Rect, pad: float = 0.0) -> bool:
    d = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(d / 3))
    for k in range(1, steps):
        t = k / steps
        if circle_rect_overlap(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, max(pad, 0.5), rect):
            return True
    return False


def point_segment_dist(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else clamp(((px - x0) * dx + (py - y0) * dy) / l2, 0.0, 1.0)
    return math.hypot(px - (x0 + dx * t), py - (y0 + dy * t))


# ==========================================================================
# Input and events
# ==========================================================================
@dataclass
class InputState:
    move: tuple[float, float] = (0.0, 0.0)          # raw -1..1 per axis
    aim: tuple[float, float] = (C.LOGICAL_W / 2, C.LOGICAL_H / 2)  # WORLD point
    press: tuple[bool, bool, bool] = (False, False, False)  # edge presses (buffered)
    dash: bool = False                               # edge press
    interact: bool = False                           # edge press (E)


@dataclass
class Event:
    kind: str
    data: dict

    def __getitem__(self, k):
        return self.data[k]

    def get(self, k, default=None):
        return self.data.get(k, default)


# ==========================================================================
# Entities
# ==========================================================================
@dataclass
class Activation:
    slot: int | None
    label: str
    elements: tuple[Element, ...]
    id: int = field(default_factory=lambda: next(_ids))
    live: int = 0
    pending: bool = True          # effects not spawned yet (windup)
    dealt: bool = False
    rejected: bool = False
    resolved: bool = False
    chained: bool = False
    seq: int = 0                  # slot activation counter at creation


@dataclass
class Actor:
    x: float
    y: float
    collider: float
    hurt: float
    id: int = field(default_factory=lambda: next(_ids))
    flash: float = 0.0
    kx: float = 0.0
    ky: float = 0.0


@dataclass
class WardLayer:
    affinity: Element
    durability: float
    max_durability: float
    life: float
    max_life: float
    source: str = "primary"       # primary | donor | guard | covenant
    label: str = ""
    act: Activation | None = None
    parry: float = 0.0            # parry window time left
    reflect: bool = False
    pulse: float = 0.0            # pulse radius on block (0 = none)
    pulse_cd: float = 0.0
    counters: list = field(default_factory=list)  # [(donor Item, power)] reactive fusion
    counter_used: bool = False
    slot: int | None = None


@dataclass
class Chain:
    count: int = 0                # actions in the current chain
    window: float = 0.0           # time left to continue
    last_slot: int | None = None
    next_stage: dict = field(default_factory=dict)  # slot -> next stage index
    contact: bool = False         # did the last action make contact
    hits: int = 0                 # contact actions in this chain
    elements: list = field(default_factory=list)    # elements of contact actions

    def reset(self) -> None:
        self.count = 0
        self.window = 0.0
        self.last_slot = None
        self.next_stage = {}
        self.contact = False
        self.hits = 0
        self.elements = []

    @property
    def open(self) -> bool:
        return self.window > 0 and self.count < C.CHAIN_MAX


@dataclass
class Action:
    slot: int
    item: Item
    stage_index: int
    stage: dict
    elements: tuple[Element, ...]
    act: Activation
    angle: float
    phase: str = "windup"         # windup | active | recovery
    t: float = 0.0
    contact: bool = False
    chained: bool = False
    finisher: bool = False
    tags: set = field(default_factory=set)
    spawned: list = field(default_factory=list)


@dataclass
class Player(Actor):
    hp: float = C.PLAYER_HP
    facing: float = 0.0
    aim: tuple = (0.0, 0.0)
    dash_time: float = 0.0
    dash_cd: float = 0.0
    dash_dir: tuple = (1.0, 0.0)
    dash_buffer: float = 0.0
    iframes: float = 0.0
    iframe_source: str = ""
    hit_iframes: float = 0.0
    hitstun: float = 0.0
    dodge_credited: bool = False
    wards: list = field(default_factory=list)       # WardLayer, outermost first
    action: Action | None = None
    chain: Chain = field(default_factory=Chain)
    buffer: list | None = None                      # [slot, time_left]
    afterimages: list = field(default_factory=list)
    afterimage_timer: float = 0.0
    slot_seq: list = field(default_factory=lambda: [0, 0, 0])


@dataclass
class Enemy(Actor):
    kind: str = "dummy"
    name: str = "Foe"
    affinity: Element = Element.ROCK
    hp: float = 1.0
    max_hp: float = 1.0
    speed: float = 50.0
    poise: float = 30.0
    max_poise: float = 30.0
    elite: bool = False
    boss: bool = False
    state: str = "spawning"
    timer: float = 0.0
    spawn_timer: float = C.ENEMY_SPAWN_TIME
    aim: tuple = (1.0, 0.0)
    facing: float = 0.0
    opening: float = 0.0          # > 0: exposed (immune components break through)
    stagger: float = 0.0
    guard: float = 0.0            # > 0: guarding (AI decides what it blocks)
    guard_half_angle: float = 70.0
    tele: list = field(default_factory=list)
    status: str = ""              # short UI label set by the AI
    ai: object = None
    data: dict = field(default_factory=dict)
    look: dict = field(default_factory=dict)
    gold: int = C.GOLD_PER_FOE
    fragment: str = ""            # elite drop name (Unblessed)
    mark: tuple | None = None     # (elements, power, slot, time_left)
    recent_hit: float = 0.0
    summoned_by: int | None = None
    knockback_immune: bool = False

    @property
    def active(self) -> bool:
        return self.spawn_timer <= 0 and self.hp > 0


@dataclass
class Strike:
    """Arc / ring / thrust hitbox (one resolution per target)."""
    hostile: bool
    shape: str
    x: float
    y: float
    angle: float
    reach: float
    half_angle: float             # radians
    power: float
    elements: tuple
    life: float
    max_life: float
    impact: float = 0.0
    knockback: float = 0.0
    act: Activation | None = None
    follow: object = None
    source: object = None
    secondary: bool = False
    hit_ids: set = field(default_factory=set)
    tags: set = field(default_factory=set)
    form: str = "Melee"


@dataclass
class Bolt:
    hostile: bool
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    power: float
    elements: tuple
    life: float
    impact: float = 0.0
    knockback: float = 0.0
    pierce: int = 0
    homing: float = 0.0
    act: Activation | None = None
    source: object = None
    secondary: bool = False
    hit_ids: set = field(default_factory=set)
    dead: bool = False
    reflected: bool = False
    tags: set = field(default_factory=set)
    max_life: float = 1.0


@dataclass
class Glyph:
    """Delayed circular blast (Paper Spell, enemy rune traps, boss pulses)."""
    hostile: bool
    x: float
    y: float
    radius: float
    delay: float
    total: float
    power: float
    elements: tuple
    impact: float = 0.0
    knockback: float = 0.0
    act: Activation | None = None
    source: object = None
    secondary: bool = False
    fired: bool = False
    life: float = 0.25            # visual time after firing
    tags: set = field(default_factory=set)


@dataclass
class Field:
    """Damage over time: a line between two points or a circular zone."""
    hostile: bool
    kind: str                     # line | zone
    x0: float
    y0: float
    x1: float
    y1: float
    radius: float
    power: float
    elements: tuple
    life: float
    max_life: float
    interval: float = 0.5
    act: Activation | None = None
    source: object = None
    last_hit: dict = field(default_factory=dict)
    tags: set = field(default_factory=set)


@dataclass
class Pickup:
    kind: str                     # gold | fragment | relic | heal
    x: float
    y: float
    value: int = 0
    payload: object = None
    label: str = ""
    auto: bool = True             # collected on touch; relics need interact
    taken: bool = False


@dataclass
class Station:
    """Hub interactable: merchant, forge, shrine, exit."""
    kind: str
    x: float
    y: float
    label: str
    radius: float = 26.0


@dataclass
class Popup:
    x: float
    y: float
    text: str
    color: tuple
    life: float = 0.9
    big: bool = False


# ==========================================================================
# Room layout
# ==========================================================================
@dataclass
class Layout:
    walls: list[Rect]
    pillars: list[Rect]
    door: Rect
    entry: tuple[float, float]


def make_layout(rng: random.Random, pillars: int = 2, kind: str = "combat") -> Layout:
    ax, ay, aw, ah = C.ARENA
    cy = ay + ah / 2
    door = Rect(C.LOGICAL_W - C.WALL, cy - 24, C.WALL, 48)
    walls = [
        Rect(0, 0, C.LOGICAL_W, C.HUD_H),
        Rect(0, 0, C.WALL, C.LOGICAL_H),
        Rect(0, C.LOGICAL_H - C.WALL, C.LOGICAL_W, C.WALL),
        Rect(door.x, 0, C.WALL, door.y),
        Rect(door.x, door.bottom, C.WALL, C.LOGICAL_H - door.bottom),
    ]
    entry = (ax + 30.0, cy)
    rects: list[Rect] = []
    if kind == "boss":
        for px, py in ((160, 96), (448, 96), (160, 256), (448, 256)):
            rects.append(Rect(px, py, C.TILE, C.TILE))
    elif kind == "combat":
        attempts = 0
        while len(rects) < pillars and attempts < 200:
            attempts += 1
            gx = rng.randrange(4, 16) * C.TILE
            gy = rng.randrange(2, 9) * C.TILE + 8
            w = C.TILE * rng.choice((1, 1, 2))
            rect = Rect(gx, gy, w, C.TILE)
            if rect.right > ax + aw - 64 or rect.bottom > ay + ah - 8:
                continue
            if any(abs(rect.x - p.x) < 96 and abs(rect.y - p.y) < 72 for p in rects):
                continue
            if circle_rect_overlap(entry[0], entry[1], 80, rect):
                continue
            rects.append(rect)
    return Layout(walls, rects, door, entry)


# ==========================================================================
# World
# ==========================================================================
class World:
    def __init__(self, build: Build, rng: random.Random, layout: Layout, hp: float | None = None,
                 runtime=None):
        self.build = build
        self.rng = rng
        self.layout = layout
        self.time = 0.0
        self.player = Player(layout.entry[0], layout.entry[1], C.PLAYER_COLLIDER_R,
                             C.PLAYER_HURT_R, hp=build.max_hp if hp is None else hp)
        self.enemies: list[Enemy] = []
        self.strikes: list[Strike] = []
        self.bolts: list[Bolt] = []
        self.glyphs: list[Glyph] = []
        self.fields: list[Field] = []
        self.pickups: list[Pickup] = []
        self.stations: list[Station] = []
        self.popups: list[Popup] = []
        self.markers: list[dict] = []     # covenant visuals: dicts drawn by the renderer
        self.acts: list[Activation] = []
        self.events: list[Event] = []
        self.hooks: dict[str, list] = {}
        self.door_open = False
        self.defeated = False
        self.shake = 0.0
        self.stats = dict(kills=0, damage_dealt=0.0, damage_taken=0.0, rejected=0, openings=0,
                          crits=0, blocks=0, parries=0, dodges=0, penalties=0, chains=0,
                          max_chain=0, resonances=0, fusion=0, gold=0)
        for s in build.slots:
            s.cooldown_left = 0.0
        self.runtime = runtime
        if runtime is not None:
            runtime.attach(self)

    # ------------------------------------------------------------ events
    def on(self, kind: str, fn) -> None:
        self.hooks.setdefault(kind, []).append(fn)

    def emit(self, kind: str, /, **data) -> Event:
        ev = Event(kind, data)
        self.events.append(ev)
        for fn in self.hooks.get(kind, ()):
            fn(self, ev)
        return ev

    def drain_events(self) -> list[Event]:
        evs, self.events = self.events, []
        return evs

    def popup(self, x, y, text, color, big=False, life=0.9) -> None:
        self.popups.append(Popup(x, y, text, color, life, big))

    # ------------------------------------------------------------ geometry
    @property
    def solids(self) -> list[Rect]:
        s = self.layout.walls + self.layout.pillars
        if not self.door_open:
            s = s + [self.layout.door]
        return s

    def los(self, x0, y0, x1, y1) -> bool:
        """True if no pillar blocks the segment (walls bound the arena anyway)."""
        return not any(segment_hits_rect(x0, y0, x1, y1, r) for r in self.layout.pillars)

    def move(self, a: Actor, dx: float, dy: float) -> None:
        steps = max(1, int(math.ceil(max(abs(dx), abs(dy)) / (a.collider * 0.5))))
        sx, sy = dx / steps, dy / steps
        solids = self.solids
        for _ in range(steps):
            a.x += sx
            for r in solids:
                a.x, a.y = push_circle_out(a.x, a.y, a.collider, r)
            a.y += sy
            for r in solids:
                a.x, a.y = push_circle_out(a.x, a.y, a.collider, r)

    def free_spot(self, radius: float, min_dist: float = C.SPAWN_MIN_DIST,
                  near: tuple | None = None, spread: float = 80.0) -> tuple[float, float]:
        ax, ay, aw, ah = C.ARENA
        p = self.player
        best, best_d = None, -1.0
        for _ in range(150):
            if near:
                x = near[0] + self.rng.uniform(-spread, spread)
                y = near[1] + self.rng.uniform(-spread, spread)
            else:
                x = self.rng.uniform(ax + radius + 8, ax + aw - radius - 8)
                y = self.rng.uniform(ay + radius + 8, ay + ah - radius - 8)
            if not (ax + radius < x < ax + aw - radius and ay + radius < y < ay + ah - radius):
                continue
            if any(circle_rect_overlap(x, y, radius + 4, r) for r in self.solids):
                continue
            if any(circles_overlap(x, y, radius + 6, e.x, e.y, e.collider) for e in self.enemies):
                continue
            d = math.hypot(x - p.x, y - p.y)
            if d >= min_dist:
                return x, y
            if d > best_d:
                best, best_d = (x, y), d
        return best if best else (ax + aw - 60, ay + ah / 2)

    # ------------------------------------------------------------ spawning
    def spawn_enemy(self, kind: str, affinity: Element, x: float | None = None,
                    y: float | None = None, elite: bool = False,
                    summoned_by: Enemy | None = None) -> Enemy:
        from . import enemies
        e = enemies.make_enemy(kind, affinity, self.rng, elite=elite)
        if x is None or y is None:
            x, y = self.free_spot(e.collider)
        e.x, e.y = x, y
        if summoned_by is not None:
            e.summoned_by = summoned_by.id
        self.enemies.append(e)
        self.emit("enemy_spawn", enemy=e)
        return e

    def new_activation(self, slot: int | None, label: str, elements) -> Activation:
        act = Activation(slot, label, tuple(elements))
        if slot is not None:
            act.seq = self.player.slot_seq[slot]
        self.acts.append(act)
        return act

    def _attach(self, effect, act: Activation | None):
        effect.act = act
        if act is not None:
            act.live += 1
        return effect

    def _release(self, effect) -> None:
        if getattr(effect, "act", None) is not None:
            effect.act.live -= 1

    def spawn_stage(self, stage: dict, elements, act: Activation | None, x: float, y: float,
                    angle: float, aim: tuple | None = None, hostile: bool = False,
                    secondary: bool = False, follow=None, source=None, tags=()) -> list:
        """Spawn the effect(s) of one stage dict. Used by player actions, fusion
        and covenant runtimes (and usable by enemy AIs). Returns the effects."""
        elements = tuple(elements)
        shape = stage["shape"]
        out = []
        tags = set(tags)
        if shape in ("arc", "thrust", "ring"):
            reach = stage.get("radius", 30) if shape == "ring" else stage.get("reach", 30)
            half = math.pi if shape == "ring" else math.radians(stage.get("half_angle", 45))
            life = max(0.06, stage.get("active", 0.1))
            s = Strike(hostile, shape, x, y, angle, reach, half, stage["power"], elements, life,
                       life, stage.get("impact", 0), stage.get("knockback", 0), follow=follow,
                       source=source, secondary=secondary, tags=tags)
            self.strikes.append(self._attach(s, act))
            out.append(s)
        elif shape == "bolt":
            n = max(1, int(stage.get("count", 0) or 1))
            spread = math.radians(stage.get("spread", 0))
            for k in range(n):
                a = angle + (k - (n - 1) / 2) * spread
                cx, cy = math.cos(a), math.sin(a)
                sp = stage.get("speed", 250)
                b = Bolt(hostile, x + cx * 10, y + cy * 10, cx * sp, cy * sp,
                         stage.get("radius", 4), stage["power"], elements,
                         stage.get("life", 1.2), stage.get("impact", 0),
                         stage.get("knockback", 0), int(stage.get("pierce", 0)),
                         stage.get("homing", 0), source=source, secondary=secondary, tags=tags,
                         max_life=stage.get("life", 1.2))
                self.bolts.append(self._attach(b, act))
                out.append(b)
        elif shape == "glyph":
            tx, ty = aim if aim else (x + math.cos(angle) * 80, y + math.sin(angle) * 80)
            rng_max = stage.get("range", 160)
            dx, dy = tx - x, ty - y
            d = math.hypot(dx, dy)
            if d > rng_max:
                tx, ty = x + dx / d * rng_max, y + dy / d * rng_max
            ax, ay, aw, ah = C.ARENA
            tx, ty = clamp(tx, ax + 8, ax + aw - 8), clamp(ty, ay + 8, ay + ah - 8)
            g = Glyph(hostile, tx, ty, stage.get("radius", 24), stage.get("delay", 0.4),
                      stage.get("delay", 0.4), stage["power"], elements, stage.get("impact", 0),
                      stage.get("knockback", 0), source=source, secondary=secondary, tags=tags)
            self.glyphs.append(self._attach(g, act))
            out.append(g)
        elif shape == "ward" and not hostile:
            layer = WardLayer(elements[0], stage["power"], stage["power"], stage["active"],
                              stage["active"], "donor" if secondary else "primary",
                              stage.get("name", "Ward"), parry=stage.get("parry", 0),
                              reflect=bool(stage.get("reflect")), pulse=stage.get("pulse", 0))
            self._attach(layer, act)
            self.add_ward(layer)
            out.append(layer)
        return out

    def add_ward(self, layer: WardLayer, outer: bool = False) -> None:
        """Primary wards replace the previous primary set; donor/guard layers stack."""
        p = self.player
        if layer.source == "primary":
            for old in p.wards:
                self._release(old)
            p.wards = [layer]
        elif outer:
            p.wards.insert(0, layer)
        else:
            p.wards.append(layer)

    # ---- hostile helpers for enemy behaviours -----------------------------
    def enemy_strike(self, e: Enemy, shape: str, reach: float, power: float, life: float = 0.12,
                     half_angle_deg: float = 60.0, angle: float | None = None,
                     follow: bool = True, impact: float = 0.0, knockback: float = 0.0,
                     elements=None, x=None, y=None) -> Strike:
        a = math.atan2(e.aim[1], e.aim[0]) if angle is None else angle
        s = Strike(True, shape, e.x if x is None else x, e.y if y is None else y, a, reach,
                   math.pi if shape == "ring" else math.radians(half_angle_deg), power,
                   tuple(elements or (e.affinity,)), life, life, impact, knockback,
                   follow=e if follow else None, source=e)
        self.strikes.append(s)
        return s

    def enemy_bolt(self, e: Enemy, angle: float, speed: float, radius: float, power: float,
                   life: float = 3.0, x=None, y=None, homing: float = 0.0, elements=None) -> Bolt:
        cx, cy = math.cos(angle), math.sin(angle)
        b = Bolt(True, (e.x if x is None else x) + cx * 10, (e.y if y is None else y) + cy * 10,
                 cx * speed, cy * speed, radius, power, tuple(elements or (e.affinity,)), life,
                 homing=homing, source=e, max_life=life)
        self.bolts.append(b)
        return b

    def enemy_glyph(self, e: Enemy, x: float, y: float, radius: float, delay: float,
                    power: float, elements=None, knockback: float = 0.0) -> Glyph:
        g = Glyph(True, x, y, radius, delay, delay, power, tuple(elements or (e.affinity,)),
                  knockback=knockback, source=e)
        self.glyphs.append(g)
        return g

    def enemy_field(self, e: Enemy, kind: str, x0, y0, x1, y1, radius: float, power: float,
                    life: float, interval: float = 0.6, elements=None) -> Field:
        f = Field(True, kind, x0, y0, x1, y1, radius, power, tuple(elements or (e.affinity,)),
                  life, life, interval, source=e)
        self.fields.append(f)
        return f

    def spawn_field(self, kind, x0, y0, x1, y1, radius, power, elements, life, interval,
                    act: Activation | None, tags=()) -> Field:
        """Friendly field (covenant runtimes, e.g. Veyra's ley line)."""
        f = Field(False, kind, x0, y0, x1, y1, radius, power, tuple(elements), life, life,
                  interval, tags=set(tags))
        self.fields.append(self._attach(f, act))
        return f

    # ------------------------------------------------------------ main step
    def update(self, dt: float, inp: InputState) -> None:
        if self.defeated:
            return
        self.time += dt
        self._update_feedback(dt)
        self._update_player(dt, inp)
        for e in self.enemies:
            self._update_enemy(e, dt)
        self._separate()
        self._update_effects(dt)
        self._resolve_activations()
        self._collect_pickups()
        dead = [e for e in self.enemies if e.hp <= 0]
        if dead:
            self.enemies = [e for e in self.enemies if e.hp > 0]
        self.emit("tick", dt=dt)

    def _update_feedback(self, dt: float) -> None:
        for pu in self.popups:
            pu.life -= dt
            pu.y -= 20 * dt
        self.popups = [pu for pu in self.popups if pu.life > 0]
        self.shake = max(0.0, self.shake - 30 * dt)
        for m in self.markers:
            if "life" in m:
                m["life"] -= dt
        self.markers = [m for m in self.markers if m.get("life", 1) > 0]

    # ------------------------------------------------------------ player
    def _update_player(self, dt: float, inp: InputState) -> None:
        p, b = self.player, self.build
        p.aim = inp.aim
        ax, ay = norm(inp.aim[0] - p.x, inp.aim[1] - p.y)
        if (ax or ay) and (p.action is None or p.action.phase == "windup"):
            p.facing = math.atan2(ay, ax)
            if p.action is not None:
                p.action.angle = p.facing
        for t in ("dash_cd", "iframes", "hit_iframes", "hitstun", "flash"):
            setattr(p, t, max(0.0, getattr(p, t) - dt))
        for s in b.slots:
            s.tick(dt)
        # input buffering
        for i, pressed in enumerate(inp.press):
            if pressed:
                p.buffer = [i, C.INPUT_BUFFER]
        if inp.dash:
            p.dash_buffer = C.DASH_BUFFER
        # chain window
        if p.action is None and p.chain.window > 0:
            p.chain.window -= dt
            if p.chain.window <= 0:
                self.end_chain("timeout")
        mx, my = inp.move
        if math.hypot(mx, my) > 1.0:
            mx, my = norm(mx, my)
        self._try_dash(mx, my)
        if p.buffer is not None and p.dash_time <= 0:
            if self.try_start(p.buffer[0]):
                p.buffer = None
            else:
                p.buffer[1] -= dt
                if p.buffer[1] <= 0:
                    p.buffer = None
        if p.dash_buffer > 0:
            p.dash_buffer -= dt
        # movement
        if p.dash_time > 0:
            p.dash_time -= dt
            vx, vy = p.dash_dir[0] * C.DASH_SPEED, p.dash_dir[1] * C.DASH_SPEED
            p.afterimage_timer -= dt
            if p.afterimage_timer <= 0:
                p.afterimages.append([p.x, p.y, 0.25])
                p.afterimage_timer = 0.03
        else:
            mult = C.MOVE_MULT[p.action.phase] if p.action else 1.0
            speed = C.PLAYER_SPEED * mult
            vx, vy = mx * speed, my * speed
        for a in p.afterimages:
            a[2] -= dt
        p.afterimages = [a for a in p.afterimages if a[2] > 0]
        self.move(p, vx * dt, vy * dt)
        self._update_action(dt)
        self._update_wards(dt)

    def _try_dash(self, mx: float, my: float) -> None:
        p = self.player
        if p.dash_buffer <= 0 or p.dash_time > 0 or p.hitstun > 0:
            return
        if p.action is not None and p.action.phase == "active":
            return                        # stays buffered until the active part ends
        req = dict(ignore_cooldown=False, keep_chain=False, distance=1.0)
        self.emit("pre_dash", req=req)
        if p.dash_cd > 0 and not req["ignore_cooldown"]:
            return
        if p.action is not None:
            self.emit("action_cancel", action=p.action, reason="dash")
            p.action = None
        if not req["keep_chain"]:
            if p.chain.count:
                self.end_chain("dash")
        d = norm(mx, my)
        if d == (0.0, 0.0):
            d = (math.cos(p.facing), math.sin(p.facing))
        p.dash_dir = d
        p.dash_time = C.DASH_TIME * req["distance"]
        p.iframes = max(p.iframes, C.DASH_IFRAMES * req["distance"])
        p.iframe_source = "dash"
        if not req["ignore_cooldown"]:
            p.dash_cd = C.DASH_COOLDOWN
        p.dodge_credited = False
        p.dash_buffer = 0.0
        self.emit("dash", flow=req["ignore_cooldown"], keep_chain=req["keep_chain"])

    def end_chain(self, reason: str) -> None:
        c = self.player.chain
        if c.count:
            self.emit("chain_end", count=c.count, hits=c.hits, reason=reason)
        c.reset()

    def can_start(self, idx: int) -> bool:
        p = self.player
        if p.hitstun > 0 or p.dash_time > 0:
            return False
        a = p.action
        if a is not None:
            if a.phase != "recovery" or not p.chain.open:
                return False
            if a.t < a.stage["recovery"] * C.CANCEL_POINT:
                return False
        slot = self.build.slots[idx]
        same_next = p.chain.open and p.chain.last_slot == idx and p.chain.next_stage.get(idx, 0) > 0
        return same_next or slot.ready

    def try_start(self, idx: int) -> bool:
        """Start slot idx now if the rules allow; returns True when it started."""
        if not self.can_start(idx):
            return False
        p, b = self.player, self.build
        slot = b.slots[idx]
        item = slot.item
        chain_open = p.chain.open
        same_next = chain_open and p.chain.last_slot == idx and p.chain.next_stage.get(idx, 0) > 0
        req = dict(slot=idx, stage_index=p.chain.next_stage[idx] if same_next else 0,
                   windup_mult=1.0, power_mult=1.0, stage=None, elements=None,
                   tags=set(), chained=chain_open, drop_ward=False)
        if chain_open and p.chain.contact:
            req["windup_mult"] *= C.CHAIN_CONTACT_WINDUP
        finisher = slot.enhanced and chain_open and p.chain.hits >= 1
        if finisher:
            req["tags"].add("finisher")
        self.emit("pre_action", req=req)        # covenant runtimes may transform this
        stage_index = min(req["stage_index"], item.stages - 1)
        stage = req["stage"] or item.stage(stage_index, slot.enhanced)
        stage = dict(stage)
        stage["windup"] *= req["windup_mult"]
        stage["power"] *= req["power_mult"]
        if "finisher" in req["tags"]:
            stage["power"] *= C.FINISHER_POWER
            stage["impact"] = stage.get("impact", 0) * C.FINISHER_IMPACT
        elements = tuple(req["elements"] or item.elements)
        # cooldown semantics: stage 0 needs a ready slot and starts its cooldown;
        # a legal follow-up stage inside the chain window adds a small extra cost.
        if same_next and stage_index > 0 and not req.get("free"):
            slot.cooldown_left += C.STAGE_EXTRA_COOLDOWN
        elif not req.get("free"):
            if not slot.trigger():
                return False
        if req["drop_ward"]:
            for w in p.wards:
                self._release(w)
            p.wards = []
        if p.action is not None:
            self.emit("action_cancel", action=p.action, reason="chain")
        p.slot_seq[idx] += 1
        act = self.new_activation(idx, stage.get("name", item.base_name), elements)
        act.chained = chain_open
        action = Action(idx, item, stage_index, stage, elements, act, p.facing,
                        chained=chain_open, finisher="finisher" in req["tags"], tags=req["tags"])
        if chain_open:
            p.chain.count += 1
        else:
            p.chain.reset()
            p.chain.count = 1
        p.chain.window = 0.0
        p.chain.last_slot = idx
        p.chain.contact = False
        self.stats["max_chain"] = max(self.stats["max_chain"], p.chain.count)
        if p.chain.count == 2:
            self.stats["chains"] += 1
        p.action = action
        # Offensive primary + defensive donor: guard layer during the commitment.
        if slot.enhanced and item.offensive:
            for d in sorted(slot.fusion_donors):
                donor = b.slots[d].item
                if donor.form is Form.DEFENSE:
                    st = donor.stage(0)
                    layer = WardLayer(donor.primary, st["power"] * C.FUSION_STRENGTH,
                                      st["power"] * C.FUSION_STRENGTH,
                                      stage["windup"] + stage["active"] + C.FUSION_GUARD_LIFE,
                                      stage["windup"] + stage["active"] + C.FUSION_GUARD_LIFE,
                                      "guard", donor.base_name)
                    self._attach(layer, act)
                    self.add_ward(layer, outer=True)
                    self.stats["fusion"] += 1
        self.emit("action_start", action=action)
        if stage["windup"] <= 0:
            self._enter_active(action)
        return True

    def _update_action(self, dt: float) -> None:
        p = self.player
        a = p.action
        if a is None:
            return
        a.t += dt
        if a.phase == "windup" and a.t >= a.stage["windup"]:
            self._enter_active(a)
        elif a.phase == "active":
            lunge = a.stage.get("lunge", 0)
            active = self._active_time(a)
            if lunge and active > 0:
                self.move(p, math.cos(a.angle) * lunge / active * dt,
                          math.sin(a.angle) * lunge / active * dt)
            if a.t >= active:
                a.phase, a.t = "recovery", 0.0
                ch = p.chain
                if a.act.rejected or ch.count == 0:
                    ch.window, ch.next_stage = 0.0, {}       # a rejected action ends the chain
                else:
                    ch.window = a.stage.get("follow", 0.4) if ch.count < C.CHAIN_MAX else 0.0
                    nxt = a.stage_index + 1
                    ch.next_stage = ({a.slot: nxt} if nxt < a.item.stages
                                     and "no_follow" not in a.tags else {})
                self.emit("action_recovery", action=a)
        elif a.phase == "recovery" and a.t >= a.stage["recovery"]:
            p.action = None
            self.emit("action_end", action=a)

    def _active_time(self, a: Action) -> float:
        return 0.08 if a.stage["shape"] == "ward" else a.stage["active"]

    def _enter_active(self, a: Action) -> None:
        p, b = self.player, self.build
        a.phase, a.t = "active", 0.0
        a.act.pending = False
        if a.stage.get("iframes"):
            p.iframes = max(p.iframes, a.stage["active"])
            p.iframe_source = "attack"
        slot = b.slots[a.slot]
        follow = p if a.stage["shape"] in ("arc", "thrust", "ring") else None
        effects = self.spawn_stage(a.stage, a.elements, a.act, p.x, p.y, a.angle, aim=p.aim,
                                   follow=follow, source=p, tags=a.tags)
        a.spawned = effects
        if slot.enhanced and slot.fusion_donors:
            self._fusion(a, effects)
        self.emit("action_active", action=a, effects=effects)

    def _fusion(self, a: Action, effects: list) -> None:
        """Enhanced-slot fusion. Secondaries are created only here (never from other
        effects), keep the donor's own elements, and never use donor cooldowns."""
        p, b = self.player, self.build
        primary = a.item
        for n, d in enumerate(sorted(b.slots[a.slot].fusion_donors)):
            donor = b.slots[d].item
            st = donor.stage(0)
            st["power"] *= C.FUSION_STRENGTH
            st["impact"] = st.get("impact", 0) * C.FUSION_STRENGTH
            if primary.form is Form.DEFENSE:
                ward = next((w for w in effects if isinstance(w, WardLayer)), None)
                if ward is None:
                    continue
                if donor.form is Form.DEFENSE:
                    inner = WardLayer(donor.primary, st["power"], st["power"], ward.life,
                                      ward.max_life, "donor", donor.base_name)
                    self._attach(inner, a.act)
                    self.add_ward(inner)          # inner layer, keeps donor affinity (R-01)
                else:
                    ward.counters.append((donor, st))
                self.stats["fusion"] += 1
                continue
            if donor.form is Form.DEFENSE:
                continue                           # handled at action start (guard layer)
            angle = a.angle
            if donor.form is Form.RANGED and primary.form is Form.RANGED:
                angle += math.radians(12) * (1 if n == 0 else -1)
            follow = p if st["shape"] in ("arc", "thrust", "ring") else None
            if st["shape"] in ("arc", "thrust"):
                st["half_angle"] = st.get("half_angle", 45) + 15
                st["reach"] = st.get("reach", 30) * 1.1
            self.spawn_stage(st, donor.elements, a.act, p.x, p.y, angle, aim=p.aim,
                             secondary=True, follow=follow, source=p, tags={"fusion"})
            self.stats["fusion"] += 1

    def _update_wards(self, dt: float) -> None:
        p = self.player
        keep = []
        for w in p.wards:
            w.life -= dt
            w.parry = max(0.0, w.parry - dt)
            w.pulse_cd = max(0.0, w.pulse_cd - dt)
            if w.life > 0 and w.durability > 0:
                keep.append(w)
            else:
                self._release(w)
        p.wards = keep

    # ------------------------------------------------------------ hits on enemies
    def strike_enemy(self, e: Enemy, power: float, elements, act: Activation | None,
                     impact: float = 0.0, knockback: float = 0.0, angle: float = 0.0,
                     form: str = "Melee", effect=None, secondary: bool = False,
                     label: str | None = None) -> HitResult | None:
        """Player-side damage pipeline: enemy guard/parry first, then the matrix
        (with openings), rejection bookkeeping, poise, marks and resonance."""
        if not e.active:
            return None
        elements = tuple(elements)
        info = dict(power=power, elements=elements, form=form, angle=angle, act=act,
                    effect=effect, x=getattr(effect, "x", self.player.x),
                    y=getattr(effect, "y", self.player.y))
        # a staggered foe cannot guard or parry
        guarded = e.ai.incoming(self, e, info) if (e.ai is not None and e.stagger <= 0) else None
        if guarded:
            self.emit("guarded", target=e, kind=guarded, act=act, x=e.x, y=e.y)
            self.popup(e.x, e.y - 24, "PARRIED" if guarded == "parry" else "BLOCKED", C.GUARD_COL)
            if guarded == "parry":
                self.end_chain("parried")
            return None
        res = resolve_hit(power, elements, e.affinity, opening=e.opening > 0)
        hx, hy = e.x, e.y - (28 if e.boss else 18)
        if res.rejected:
            self.stats["rejected"] += 1
            if act is not None:
                act.rejected = True
            counter = counter_element(e.affinity)
            self.emit("rejected", target=e, elements=elements, counter=counter, act=act,
                      x=e.x, y=e.y)
            names = "/".join(el.value for el in elements)
            self.popup(hx, hy, "REJECTED", C.REJECT_COL, big=True)
            self.popup(hx, hy + 12, f"{e.affinity.value} rejects {names} - use {counter.value}",
                       C.TEXT, life=1.6)
            if act is not None and act.slot is not None:
                self.end_chain("rejected")
            return res
        dmg = res.total
        e.hp -= dmg
        e.flash = 0.1
        e.recent_hit = 1.0
        self.stats["damage_dealt"] += dmg
        if act is not None:
            act.dealt = True
        if res.breakthrough:
            self.stats["openings"] += 1
        if res.critical:
            self.stats["crits"] += 1
        text = label or res.label
        col = {"OPENING": C.OPENING_COL, "CRIT": C.GOLD}.get(res.label, C.TEXT)
        self.popup(hx, hy, f"{text} {dmg:.0f}" if text != "HIT" else f"{dmg:.0f}", col,
                   big=res.label != "HIT")
        if res.critical or res.breakthrough:
            self.shake = max(self.shake, 2.5)
        # poise / stagger (only from damaging hits; overpower is deferred)
        if impact > 0 and e.stagger <= 0:
            e.poise -= impact
            if e.poise <= 0:
                e.poise = e.max_poise
                e.stagger = C.STAGGER_TIME * (0.6 if e.boss else 1.0)
                e.tele = []
                e.state = "stagger"
                if e.ai is not None:
                    e.ai.on_stagger(self, e)
                self.emit("stagger", target=e)
                self.popup(e.x, e.y - 36, "STAGGER", C.OPENING_COL)
        if knockback and not e.boss and not e.knockback_immune:
            e.kx, e.ky = math.cos(angle) * knockback, math.sin(angle) * knockback
        if e.ai is not None:
            e.ai.on_damaged(self, e, res, info)
        self.emit("hit", target=e, result=res, act=act, effect=effect, form=form,
                  secondary=secondary, x=e.x, y=e.y)
        # chain contact, marks and resonance
        p = self.player
        a = p.action
        if act is not None and a is not None and act is a.act:
            if not a.contact:
                a.contact = True
                p.chain.contact = True
                p.chain.hits += 1
                p.chain.elements.extend(el for el in elements if el not in p.chain.elements)
        if act is not None and act.slot is not None:
            if e.mark and act.chained and e.mark[2] != act.slot and \
                    set(e.mark[0]) != set(elements) and e.hp > 0:
                m_el, m_pow = e.mark[0], e.mark[1]
                e.mark = None
                burst = resolve_hit(m_pow * C.RESONANCE_RATIO, m_el, e.affinity,
                                    opening=e.opening > 0)
                if not burst.rejected:
                    e.hp -= burst.total
                    self.stats["damage_dealt"] += burst.total
                    self.stats["resonances"] += 1
                    self.popup(e.x, e.y - 40, f"RESONANCE {burst.total:.0f}", C.PAPER_COL, big=True)
                    self.emit("resonance", target=e, result=burst, x=e.x, y=e.y)
            else:
                e.mark = (elements, power, act.slot, C.MARK_TIME)
        if e.hp <= 0:
            self._kill(e)
        return res

    def _kill(self, e: Enemy) -> None:
        self.stats["kills"] += 1
        self.shake = max(self.shake, 6.0 if e.boss else 3.0)
        if e.ai is not None:
            e.ai.on_death(self, e)
        if e.gold:
            self.pickups.append(Pickup("gold", e.x, e.y, e.gold, label=f"+{e.gold} gold"))
        self.emit("kill", enemy=e, x=e.x, y=e.y)
        # summons vanish with their summoner (no orphan reinforcements)
        for o in self.enemies:
            if o.summoned_by == e.id and o.hp > 0:
                o.hp = 0
                o.gold = 0
                self.emit("kill", enemy=o, x=o.x, y=o.y, dispelled=True)

    # ------------------------------------------------------------ hits on the player
    def hit_player(self, power: float, elements, source: Enemy | None = None,
                   kind: str = "melee", effect=None) -> str:
        """Hostile damage pipeline. Returns dodged | evaded | ignored | blocked |
        parried | reflected | hit."""
        p = self.player
        elements = tuple(elements)
        if p.iframes > 0:
            if p.iframe_source == "dash":
                if not p.dodge_credited:
                    p.dodge_credited = True
                    self.stats["dodges"] += 1
                    self.popup(p.x, p.y - 26, "DODGE", C.SCISSORS_COL)
                    self.emit("dodge", source=source, kind=kind)
                return "dodged"
            return "evaded"
        if p.hit_iframes > 0:
            return "ignored"
        if p.wards:
            outer = p.wards[0]
            parry = outer.parry > 0
            durs = [(w.affinity, w.durability * (2 if (parry and i == 0) else 1))
                    for i, w in enumerate(p.wards)]
            res = resolve_shield_layers(power, elements, durs)
            for i, (w, rep) in enumerate(zip(p.wards, res.layers)):
                loss = rep.absorbed / 2 if (parry and i == 0) else rep.absorbed
                w.durability = max(0.0, w.durability - loss)
            outcome = "blocked"
            if res.meaningful:
                self.stats["blocks"] += 1
                if parry:
                    outcome = "parried"
                    self.stats["parries"] += 1
                    outer.parry = 0.0
                    self.popup(p.x, p.y - 30, "PARRY", C.OPENING_COL, big=True)
                    if source is not None and source.ai is not None:
                        source.ai.on_parried(self, source)
                    self.emit("parry", source=source, kind=kind)
                elif res.absorbed == 0:
                    self.popup(p.x, p.y - 30, "WARD IMMUNE", C.TEXT)
                else:
                    self.popup(p.x, p.y - 30, f"BLOCK {res.absorbed:.0f}", C.GUARD_COL)
                self.emit("block", result=res, source=source, kind=kind, wards=list(p.wards),
                          parried=parry)
                self._ward_reactions(source)
                if kind == "bolt" and effect is not None and outer.reflect and res.overflow <= 0:
                    self._reflect(effect, outer)
                    outcome = "reflected"
            broken = [w for w in p.wards if w.durability <= 0]
            if broken:
                self.popup(p.x, p.y - 40, "WARD BROKEN", C.HOSTILE)
                self.emit("ward_break", wards=broken)
            if res.overflow > 0:
                self._damage_body(res.overflow, source)
                return "hit"
            return outcome
        self._damage_body(resolve_hit(power, elements, None).total, source)
        return "hit"

    def _ward_reactions(self, source: Enemy | None) -> None:
        p = self.player
        for w in list(p.wards):
            if w.counters and not w.counter_used:
                w.counter_used = True
                for donor, st in w.counters:
                    ang = (math.atan2(source.y - p.y, source.x - p.x) if source is not None
                           else p.facing)
                    follow = p if st["shape"] in ("arc", "thrust", "ring") else None
                    self.spawn_stage(st, donor.elements, w.act, p.x, p.y, ang,
                                     aim=(source.x, source.y) if source else None,
                                     secondary=True, follow=follow, source=p,
                                     tags={"fusion", "counter"})
                    self.emit("fusion_counter", donor=donor)
            if w.pulse and w.pulse_cd <= 0:
                w.pulse_cd = 0.5
                st = dict(shape="ring", radius=w.pulse, power=w.max_durability * 0.4, impact=25,
                          knockback=260, active=0.12)
                self.spawn_stage(st, (w.affinity,), w.act, p.x, p.y, 0.0, secondary=True,
                                 follow=p, source=p, tags={"pulse"})

    def _reflect(self, bolt: Bolt, ward: WardLayer) -> None:
        bolt.hostile = False
        bolt.reflected = True
        bolt.vx, bolt.vy = -bolt.vx, -bolt.vy
        bolt.elements = (ward.affinity,)
        bolt.hit_ids = {self.player.id}
        bolt.life = 1.5
        act = self.new_activation(None, "Reflect", bolt.elements)
        act.pending = False
        self._attach(bolt, act)
        self.popup(self.player.x, self.player.y - 40, "REFLECT", C.PAPER_COL)

    def _damage_body(self, amount: float, source: Enemy | None) -> None:
        p = self.player
        p.hp -= amount
        p.hit_iframes = C.HIT_IFRAMES
        p.flash = 0.15
        self.stats["damage_taken"] += amount
        self.popup(p.x, p.y - 26, f"-{amount:.0f}", C.HP_COL, big=True)
        self.shake = max(self.shake, 5.0)
        if p.action is not None and p.action.phase in ("windup", "active"):
            self.emit("action_cancel", action=p.action, reason="hurt")
            p.action = None
        p.hitstun = C.HITSTUN
        self.end_chain("hurt")
        self.emit("hurt", amount=amount, source=source)
        if p.hp <= 0:
            p.hp = 0
            self.defeated = True
            self.emit("defeat")

    # ------------------------------------------------------------ effects
    def _strike_hits(self, s: Strike, x: float, y: float, r: float) -> bool:
        dx, dy = x - s.x, y - s.y
        d = math.hypot(dx, dy)
        if d > s.reach + r:
            return False
        if s.shape != "ring" and d > r:
            slack = math.asin(min(1.0, r / d))
            if angle_diff(math.atan2(dy, dx), s.angle) > s.half_angle + slack:
                return False
        # strikes do not pass through pillars (review R-04)
        return "penetrate" in s.tags or self.los(s.x, s.y, x, y)

    def _update_effects(self, dt: float) -> None:
        p = self.player
        active = [e for e in self.enemies if e.active]
        # strikes
        for s in self.strikes:
            s.life -= dt
            if s.follow is not None:
                s.x, s.y = s.follow.x, s.follow.y
            if s.hostile:
                if p.id not in s.hit_ids and self._strike_hits(s, p.x, p.y, p.hurt):
                    if s.source is None or s.source.hp > 0:
                        s.hit_ids.add(p.id)
                        self.hit_player(s.power, s.elements, s.source, "melee", s)
            else:
                for e in active:
                    if e.id in s.hit_ids or e.hp <= 0:
                        continue
                    if self._strike_hits(s, e.x, e.y, e.hurt):
                        s.hit_ids.add(e.id)
                        ang = s.angle if s.shape != "ring" else math.atan2(e.y - s.y, e.x - s.x)
                        self.strike_enemy(e, s.power, s.elements, s.act, s.impact, s.knockback,
                                          ang, s.form, s, s.secondary)
        for s in [s for s in self.strikes if s.life <= 0]:
            self._release(s)
            self.emit("effect_end", effect=s, x=s.x, y=s.y, reason="expired")
        self.strikes = [s for s in self.strikes if s.life > 0]
        # bolts
        solids = self.solids
        for b in self.bolts:
            if b.dead:
                continue
            b.life -= dt
            if b.homing and not b.hostile and active:
                tgt = min(active, key=lambda e: math.hypot(e.x - b.x, e.y - b.y))
                if math.hypot(tgt.x - b.x, tgt.y - b.y) < 220:
                    sp = math.hypot(b.vx, b.vy)
                    cur = math.atan2(b.vy, b.vx)
                    want = math.atan2(tgt.y - b.y, tgt.x - b.x)
                    delta = (want - cur + math.pi) % (2 * math.pi) - math.pi
                    cur += clamp(delta, -b.homing * dt, b.homing * dt)
                    b.vx, b.vy = math.cos(cur) * sp, math.sin(cur) * sp
            b.x += b.vx * dt
            b.y += b.vy * dt
            if b.life <= 0 or any(circle_rect_overlap(b.x, b.y, b.radius * 0.6, r) for r in solids):
                b.dead = True
                continue
            if b.hostile:
                if p.id not in b.hit_ids and circles_overlap(b.x, b.y, b.radius, p.x, p.y, p.hurt):
                    b.hit_ids.add(p.id)
                    out = self.hit_player(b.power, b.elements, b.source, "bolt", b)
                    if out not in ("dodged", "evaded", "reflected"):
                        b.dead = True
            else:
                for e in active:
                    if e.hp > 0 and e.id not in b.hit_ids and circles_overlap(
                            b.x, b.y, b.radius, e.x, e.y, e.hurt):
                        b.hit_ids.add(e.id)
                        ang = math.atan2(b.vy, b.vx)
                        self.strike_enemy(e, b.power, b.elements, b.act, b.impact, b.knockback,
                                          ang, "Ranged", b, b.secondary)
                        if b.pierce > 0:
                            b.pierce -= 1
                        else:
                            b.dead = True
                            break
        for b in [b for b in self.bolts if b.dead]:
            self._release(b)
            self.emit("effect_end", effect=b, x=b.x, y=b.y,
                      reason="expired" if b.life <= 0 else "hit")
        self.bolts = [b for b in self.bolts if not b.dead]
        # delayed glyphs
        for g in self.glyphs:
            if not g.fired:
                g.delay -= dt
                if g.delay <= 0:
                    g.fired = True
                    if g.hostile:
                        if circles_overlap(g.x, g.y, g.radius, p.x, p.y, p.hurt):
                            self.hit_player(g.power, g.elements, g.source, "area", g)
                    else:
                        for e in active:
                            if e.hp > 0 and circles_overlap(g.x, g.y, g.radius, e.x, e.y, e.hurt):
                                ang = math.atan2(e.y - g.y, e.x - g.x)
                                self.strike_enemy(e, g.power, g.elements, g.act, g.impact,
                                                  g.knockback, ang, "Ranged", g, g.secondary)
                    self.emit("glyph_fire", effect=g, x=g.x, y=g.y)
            else:
                g.life -= dt
        for g in [g for g in self.glyphs if g.fired and g.life <= 0]:
            self._release(g)
            self.emit("effect_end", effect=g, x=g.x, y=g.y, reason="fired")
        self.glyphs = [g for g in self.glyphs if not (g.fired and g.life <= 0)]
        # fields
        for f in self.fields:
            f.life -= dt
            targets = [p] if f.hostile else active
            for t in targets:
                hr = t.hurt
                if f.kind == "line":
                    inside = point_segment_dist(t.x, t.y, f.x0, f.y0, f.x1, f.y1) <= f.radius + hr
                else:
                    inside = circles_overlap(f.x0, f.y0, f.radius, t.x, t.y, hr)
                if not inside or self.time - f.last_hit.get(t.id, -99) < f.interval:
                    continue
                f.last_hit[t.id] = self.time
                if f.hostile:
                    self.hit_player(f.power, f.elements, f.source, "area", f)
                elif t.hp > 0:
                    self.strike_enemy(t, f.power, f.elements, f.act, 0, 0, 0.0, "Ranged", f, True)
        for f in [f for f in self.fields if f.life <= 0]:
            self._release(f)
        self.fields = [f for f in self.fields if f.life > 0]

    def _resolve_activations(self) -> None:
        """Apply the bounded rejection penalty once per activation, after all of its
        effects ended, only if it was rejected and never dealt damage."""
        keep = []
        for act in self.acts:
            if act.pending or act.live > 0:
                keep.append(act)
                continue
            if act.resolved:
                continue
            act.resolved = True
            if act.rejected and not act.dealt and act.slot is not None:
                slot = self.build.slots[act.slot]
                stale = self.player.slot_seq[act.slot] != act.seq   # slot reused since
                if not stale:
                    pen = reject_penalty(slot)
                    slot.cooldown_left = max(0.0, slot.cooldown_left) + pen
                    slot.penalty_flash = 1.0
                    self.stats["penalties"] += 1
                    self.emit("penalty", slot=act.slot, seconds=pen)
        self.acts = keep

    # ------------------------------------------------------------ enemies
    def _update_enemy(self, e: Enemy, dt: float) -> None:
        if e.hp <= 0:
            return
        if e.spawn_timer > 0:
            e.spawn_timer -= dt
            return
        e.flash = max(0.0, e.flash - dt)
        e.opening = max(0.0, e.opening - dt)
        e.recent_hit = max(0.0, e.recent_hit - dt)
        if e.mark:
            t = e.mark[3] - dt
            e.mark = (e.mark[0], e.mark[1], e.mark[2], t) if t > 0 else None
        if e.recent_hit <= 0:
            e.poise = min(e.max_poise, e.poise + C.POISE_REGEN * dt)
        if e.kx or e.ky:
            self.move(e, e.kx * dt, e.ky * dt)
            decay = max(0.0, 1 - 8 * dt)
            e.kx *= decay
            e.ky *= decay
            if abs(e.kx) + abs(e.ky) < 5:
                e.kx = e.ky = 0.0
        if e.stagger > 0:
            e.stagger -= dt
            e.status = "STAGGER"
            if e.stagger <= 0:
                e.state = "recover"
                e.timer = 0.2
            return
        if e.ai is not None:
            e.ai.update(self, e, dt)

    def _separate(self) -> None:
        p = self.player
        live = [e for e in self.enemies if e.hp > 0 and e.spawn_timer <= 0]
        for i, a in enumerate(live):
            dx, dy = a.x - p.x, a.y - p.y
            d = math.hypot(dx, dy)
            mind = a.collider + p.collider
            if d < mind:
                ux, uy = norm(dx, dy) if d > 1e-6 else (1.0, 0.0)
                self.move(a, ux * (mind - d), uy * (mind - d))
            for b in live[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy)
                mind = a.collider + b.collider
                if d < mind:
                    ux, uy = norm(dx, dy) if d > 1e-6 else (0.0, 1.0)
                    push = (mind - d) / 2
                    self.move(a, -ux * push, -uy * push)
                    self.move(b, ux * push, uy * push)

    # ------------------------------------------------------------ pickups
    def _collect_pickups(self) -> None:
        p = self.player
        for pk in self.pickups:
            if pk.taken or not pk.auto:
                continue
            if math.hypot(pk.x - p.x, pk.y - p.y) < 16:
                pk.taken = True
                if pk.kind == "gold":
                    self.build.gold += pk.value
                    self.stats["gold"] += pk.value
                    self.popup(pk.x, pk.y - 10, pk.label, C.GOLD)
                self.emit("pickup", pickup=pk)
        self.pickups = [pk for pk in self.pickups if not pk.taken]

    def nearest_interactable(self, radius: float = 28.0):
        p = self.player
        best, bd = None, radius
        for obj in list(self.stations) + [pk for pk in self.pickups if not pk.auto]:
            d = math.hypot(obj.x - p.x, obj.y - p.y)
            if d < bd:
                best, bd = obj, d
        return best

    @property
    def alive_enemies(self) -> list[Enemy]:
        return [e for e in self.enemies if e.hp > 0]
