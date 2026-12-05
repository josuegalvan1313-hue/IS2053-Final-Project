"""Headless simulation: bodies, collisions, abilities, enemies, rooms and the run loop.

No pygame imports. Positions are FLOOR positions (an actor's feet); the renderer
draws sprites above that anchor. Every actor keeps three independent shapes:
  * collider    - floor circle used for movement / wall collision
  * hurtbox     - circle used when hostile effects test for hits
  * visual      - whatever the renderer draws (not used by the rules)
"""
from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, field

from . import config as C
from .rules import (ELEMENTS, Ability, Build, Element, Form, Reward, apply_reward,
                    generate_forbidden, generate_rewards, resolve_damage, resolve_shield)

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
    """Return a position where the circle no longer overlaps rect."""
    qx = clamp(cx, rect.x, rect.right)
    qy = clamp(cy, rect.y, rect.bottom)
    dx, dy = cx - qx, cy - qy
    d2 = dx * dx + dy * dy
    if d2 >= r * r:
        return cx, cy
    if d2 > 1e-12:
        d = math.sqrt(d2)
        return qx + dx / d * r, qy + dy / d * r
    # Centre inside the rectangle: leave by the shallowest side.
    pens = [(cx - rect.x, -1, 0), (rect.right - cx, 1, 0),
            (cy - rect.y, 0, -1), (rect.bottom - cy, 0, 1)]
    pen, sx, sy = min(pens)
    return cx + sx * (pen + r), cy + sy * (pen + r)


def circles_overlap(ax, ay, ar, bx, by, br) -> bool:
    return (ax - bx) ** 2 + (ay - by) ** 2 < (ar + br) ** 2


# ==========================================================================
# Input
# ==========================================================================
@dataclass
class InputState:
    move: tuple[float, float] = (0.0, 0.0)          # raw -1..1 per axis
    aim: tuple[float, float] = (C.LOGICAL_W / 2, C.LOGICAL_H / 2)  # world point
    fire: tuple[bool, bool, bool] = (False, False, False)  # held slot buttons
    dash: bool = False                               # pressed this frame


# ==========================================================================
# Entities
# ==========================================================================
@dataclass
class Actor:
    x: float
    y: float
    collider: float
    hurt: float
    id: int = field(default_factory=lambda: next(_ids))
    flash: float = 0.0
    kx: float = 0.0   # knockback velocity
    ky: float = 0.0


@dataclass
class Shield:
    affinity: Element
    durability: float
    max_durability: float
    life: float
    max_life: float
    secondary: bool = False
    counters: list = field(default_factory=list)   # [(elements, power)] from fusion
    counter_used: bool = False
    favor_blocks: int = 0


@dataclass
class Player(Actor):
    hp: float = C.PLAYER_HP
    facing: float = 0.0
    dash_time: float = 0.0
    dash_cd: float = 0.0
    dash_dir: tuple[float, float] = (1.0, 0.0)
    iframes: float = 0.0
    hit_iframes: float = 0.0
    dodge_credited: bool = False
    shield: Shield | None = None
    afterimages: list = field(default_factory=list)  # [x, y, life]
    afterimage_timer: float = 0.0


@dataclass
class Enemy(Actor):
    affinity: Element = Element.ROCK
    hp: float = 1.0
    max_hp: float = 1.0
    speed: float = 50.0
    stats: dict = field(default_factory=dict)
    state: str = "spawning"     # spawning chase windup lunge recover
    timer: float = 0.0          # state timer
    attack_cd: float = 0.0
    spawn_timer: float = C.ENEMY_SPAWN_TIME
    aim: tuple[float, float] = (1.0, 0.0)
    guardian: bool = False
    attack: str = ""            # guardian: burst / slam
    next_affinity: Element | None = None
    shift_timer: float = 0.0
    lunge_hit: bool = False
    stuck: float = 0.0

    @property
    def active(self) -> bool:
        return self.spawn_timer <= 0 and self.hp > 0

    @property
    def name(self) -> str:
        return self.stats.get("name", "?")


@dataclass
class MeleeHit:
    hostile: bool
    x: float
    y: float
    angle: float
    reach: float
    half_angle: float
    damage: float
    elements: tuple[Element, ...]
    life: float
    max_life: float
    secondary: bool = False
    hit_ids: set = field(default_factory=set)


@dataclass
class Projectile:
    hostile: bool
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    damage: float
    elements: tuple[Element, ...]
    life: float
    secondary: bool = False
    hit_ids: set = field(default_factory=set)
    dead: bool = False


@dataclass
class Blast:
    """Instant circular area effect (enemy slam, fusion counter burst)."""
    hostile: bool
    x: float
    y: float
    radius: float
    damage: float
    elements: tuple[Element, ...]
    secondary: bool = False
    life: float = 0.25
    resolved: bool = False


@dataclass
class Popup:
    x: float
    y: float
    text: str
    color: tuple
    life: float = 0.8
    big: bool = False


# ==========================================================================
# Rooms
# ==========================================================================
@dataclass
class Room:
    index: int
    guardian: bool
    walls: list[Rect]
    pillars: list[Rect]
    door: Rect
    waves: list[list[Element]]
    entry: tuple[float, float]


def make_room(index: int, guardian: bool, rng: random.Random) -> Room:
    ax, ay, aw, ah = C.ARENA
    cy = ay + ah / 2
    door = Rect(C.LOGICAL_W - C.WALL, cy - 24, C.WALL, 48)
    walls = [
        Rect(0, 0, C.LOGICAL_W, C.HUD_H),                                   # top
        Rect(0, 0, C.WALL, C.LOGICAL_H),                                    # left
        Rect(0, C.LOGICAL_H - C.WALL, C.LOGICAL_W, C.WALL),                 # bottom
        Rect(door.x, 0, C.WALL, door.y),                                    # right, above door
        Rect(door.x, door.bottom, C.WALL, C.LOGICAL_H - door.bottom),       # right, below door
    ]
    entry = (ax + 30.0, cy)
    pillars: list[Rect] = []
    if guardian:
        for px, py in ((192, 96), (416, 96), (192, 256), (416, 256)):
            pillars.append(Rect(px, py, C.TILE, C.TILE))
        waves: list[list[Element]] = []
    else:
        n_pillars = rng.randint(*C.PILLARS)
        attempts = 0
        while len(pillars) < n_pillars and attempts < 200:
            attempts += 1
            gx = rng.randrange(3, 17) * C.TILE
            gy = rng.randrange(2, 9) * C.TILE + 8
            w = C.TILE * rng.choice((1, 1, 2))
            rect = Rect(gx, gy, w, C.TILE)
            if rect.right > ax + aw - 64 or rect.bottom > ay + ah - 8:
                continue
            if any(abs(rect.x - p.x) < 80 and abs(rect.y - p.y) < 64 for p in pillars):
                continue
            if circle_rect_overlap(entry[0], entry[1], 70, rect):
                continue
            pillars.append(rect)
        count = C.ROOM_ENEMIES[min(index, len(C.ROOM_ENEMIES) - 1)]
        affs = [rng.choice(ELEMENTS) for _ in range(count)]
        if len(set(affs)) < 2:          # always at least two affinities per room
            affs[0] = rng.choice([e for e in ELEMENTS if e is not affs[1]])
        half = (count + 1) // 2
        waves = [affs[:half], affs[half:]]
    return Room(index, guardian, walls, pillars, door, waves, entry)


# ==========================================================================
# The run
# ==========================================================================
PHASES = ("combat", "reward", "forbidden", "explore", "victory", "defeat")


class Run:
    """A single expedition. Owns all temporary state; a restart builds a new Run."""

    def __init__(self, allegiance, abilities: list[Ability], seed: int | None = None):
        self.seed = seed if seed is not None else random.randrange(1 << 30)
        self.rng = random.Random(self.seed)
        self.start_abilities = list(abilities)
        self.build = Build.new(allegiance, list(abilities))
        self.player = Player(0, 0, C.PLAYER_COLLIDER_R, C.PLAYER_HURT_R, hp=self.build.max_hp)
        self.total_rooms = C.COMBAT_ROOMS + 1
        self.room_index = -1
        self.phase = "combat"
        self.time = 0.0
        self.rewards: list[Reward] = []
        self.rewards_taken = 0
        self.message = ""
        self.banners: list[list] = []          # [text, life, color]
        self.popups: list[Popup] = []
        self.shake = 0.0
        self.stats = dict(kills=0, damage_dealt=0.0, damage_taken=0.0, blocks=0, crits=0,
                          immune_hits=0, fusion_procs=0, dodges=0)
        self.enter_room(0)

    # ------------------------------------------------------------------ rooms
    @property
    def room_is_guardian(self) -> bool:
        return self.room_index == self.total_rooms - 1

    @property
    def door_open(self) -> bool:
        return self.phase == "explore"

    @property
    def solids(self) -> list[Rect]:
        solids = self.room.walls + self.room.pillars
        if not self.door_open:
            solids = solids + [self.room.door]
        return solids

    def enter_room(self, index: int) -> None:
        self.room_index = index
        self.room = make_room(index, self.room_is_guardian, self.rng)
        self.enemies: list[Enemy] = []
        self.melees: list[MeleeHit] = []
        self.projectiles: list[Projectile] = []
        self.blasts: list[Blast] = []
        self.wave = 0
        self.wave_delay = 0.4
        p = self.player
        p.x, p.y = self.room.entry
        p.shield = None
        p.dash_time = 0.0
        p.kx = p.ky = 0.0
        self.phase = "combat"
        if self.room_is_guardian:
            self.banner(C.GUARDIAN_TEXT, C.GOLD, 3.0)
        else:
            self.banner(f"Room {index + 1} / {self.total_rooms}", C.TEXT, 1.6)

    def spawn_wave(self) -> None:
        if self.room.guardian:
            self.spawn_guardian()
        else:
            for aff in self.room.waves[self.wave]:
                self.spawn_enemy(aff)
        self.wave += 1

    def _free_spot(self, radius: float) -> tuple[float, float]:
        ax, ay, aw, ah = C.ARENA
        p = self.player
        best, best_d = None, -1.0
        for _ in range(120):
            x = self.rng.uniform(ax + radius + 8, ax + aw - radius - 8)
            y = self.rng.uniform(ay + radius + 8, ay + ah - radius - 8)
            if any(circle_rect_overlap(x, y, radius + 4, r) for r in self.solids):
                continue
            if any(circles_overlap(x, y, radius + 6, e.x, e.y, e.collider) for e in self.enemies):
                continue
            d = math.hypot(x - p.x, y - p.y)
            if d >= C.SPAWN_MIN_DIST:
                return x, y
            if d > best_d:
                best, best_d = (x, y), d
        return best if best else (ax + aw - 60, ay + ah / 2)

    def spawn_enemy(self, aff: Element) -> Enemy:
        st = C.ENEMY_STATS[aff.value]
        x, y = self._free_spot(st["collider"])
        e = Enemy(x, y, st["collider"], st["hurt"], affinity=aff, hp=st["hp"], max_hp=st["hp"],
                  speed=st["speed"], stats=st, attack_cd=self.rng.uniform(0.3, 1.0))
        self.enemies.append(e)
        return e

    def spawn_guardian(self) -> Enemy:
        g = C.GUARDIAN
        ax, ay, aw, ah = C.ARENA
        aff = self.rng.choice(ELEMENTS)
        e = Enemy(ax + aw * 0.72, ay + ah / 2, g["collider"], g["hurt"], affinity=aff,
                  hp=g["hp"], max_hp=g["hp"], speed=g["speed"], stats=g, guardian=True,
                  spawn_timer=1.4, attack_cd=1.0, shift_timer=g["shift_every"])
        self.enemies.append(e)
        return e

    # --------------------------------------------------------------- feedback
    def banner(self, text: str, color=C.TEXT, life: float = 2.2) -> None:
        self.banners.append([text, life, color])

    def popup(self, x, y, text, color, big=False, life=0.8) -> None:
        self.popups.append(Popup(x, y, text, color, life, big))

    def favor(self, event: str) -> None:
        if self.build.gain_favor(event):
            info_god = self.build.allegiance.value
            self.banner(C.DIVINE_EVOLUTION, C.GOLD, 3.0)
            self.banner(f"Blessing of {info_god} evolved", C.GOLD, 3.0)
            self.shake = max(self.shake, 4.0)

    def essence(self, amount: float) -> None:
        if self.build.gain_essence(amount):
            self.banner("Forbidden power stirs. Clear the room to claim it.", C.UNBLESSED_COL, 3.0)

    # ------------------------------------------------------------- main step
    def update(self, dt: float, inp: InputState) -> None:
        self._update_feedback(dt)
        if self.phase in ("reward", "forbidden", "victory", "defeat"):
            return
        self.time += dt
        self._update_player(dt, inp)
        if self.phase == "combat":
            self._update_waves(dt)
        for e in self.enemies:
            self._update_enemy(e, dt)
        self._separate()
        self._update_effects(dt)
        self.enemies = [e for e in self.enemies if e.hp > 0]
        if self.phase == "combat":
            self._check_clear()
        if self.phase == "explore" and self.player.x > self.room.door.x - 2:
            self.enter_room(self.room_index + 1)

    def _update_feedback(self, dt: float) -> None:
        for pu in self.popups:
            pu.life -= dt
            pu.y -= 22 * dt
        self.popups = [pu for pu in self.popups if pu.life > 0]
        for b in self.banners:
            b[1] -= dt
        self.banners = [b for b in self.banners if b[1] > 0]
        self.shake = max(0.0, self.shake - 30 * dt)

    def _update_waves(self, dt: float) -> None:
        waves = 1 if self.room.guardian else len(self.room.waves)
        if self.wave < waves and not any(e.hp > 0 for e in self.enemies):
            self.wave_delay -= dt
            if self.wave_delay <= 0:
                self.spawn_wave()
                self.wave_delay = 0.6

    def _check_clear(self) -> None:
        waves = 1 if self.room.guardian else len(self.room.waves)
        if self.wave >= waves and not self.enemies:
            self.on_room_clear()

    def on_room_clear(self) -> None:
        self.player.shield = None
        self.melees.clear()
        self.projectiles.clear()
        self.blasts.clear()
        if self.room_is_guardian:
            self.phase = "victory"
            return
        self.player.hp = min(self.build.max_hp, self.player.hp + C.ROOM_CLEAR_HEAL)
        self.favor("room_clear")
        self.essence(C.ESSENCE_ROOM_CLEAR)
        self.rewards = generate_rewards(self.build, self.rng, 3,
                                        require_fusion=self.rewards_taken == 0)
        self.message = C.ROOM_REWARD
        self.phase = "reward"

    # ----------------------------------------------------------- reward flow
    def choose_reward(self, i: int) -> bool:
        if self.phase not in ("reward", "forbidden") or not 0 <= i < len(self.rewards):
            return False
        ok, heal, msg = apply_reward(self.build, self.rewards[i])
        if not ok:
            self.message = f"Cannot take that: {msg}"   # stay on the screen; skip still works
            return False
        if heal:
            self.player.hp = min(self.build.max_hp, self.player.hp + heal)
        if self.phase == "reward":
            self.rewards_taken += 1
        self._after_reward()
        return True

    def skip_reward(self) -> None:
        if self.phase in ("reward", "forbidden"):
            if self.phase == "forbidden":
                self.build.forbidden_pending = False
                self.build.forbidden_taken = True
            self._after_reward()

    def _after_reward(self) -> None:
        if self.phase == "reward" and self.build.forbidden_pending:
            options = generate_forbidden(self.build, self.rng)
            if options:
                self.rewards = options
                self.message = C.FORBIDDEN_EVOLUTION
                self.phase = "forbidden"
                return
        self.rewards = []
        self.message = ""
        self.phase = "explore"
        self.banner("The way forward opens  ->", C.GOLD, 2.5)

    # ---------------------------------------------------------------- player
    def _update_player(self, dt: float, inp: InputState) -> None:
        p, b = self.player, self.build
        mods = b.mods
        ax, ay = norm(inp.aim[0] - p.x, inp.aim[1] - p.y)
        if ax or ay:
            p.facing = math.atan2(ay, ax)
        p.dash_cd = max(0.0, p.dash_cd - dt)
        p.iframes = max(0.0, p.iframes - dt)
        p.hit_iframes = max(0.0, p.hit_iframes - dt)
        p.flash = max(0.0, p.flash - dt)
        mx, my = inp.move
        if math.hypot(mx, my) > 1.0:            # normalised diagonal movement
            mx, my = norm(mx, my)
        if inp.dash and p.dash_cd <= 0 and p.dash_time <= 0:
            d = norm(mx, my)
            if d == (0.0, 0.0):
                d = (math.cos(p.facing), math.sin(p.facing))
            p.dash_dir = d
            p.dash_time = C.DASH_TIME
            p.iframes = C.DASH_IFRAMES
            p.dash_cd = C.DASH_COOLDOWN * mods.dash_cooldown
            p.dodge_credited = False
        if p.dash_time > 0:
            p.dash_time -= dt
            vx, vy = p.dash_dir[0] * C.DASH_SPEED, p.dash_dir[1] * C.DASH_SPEED
            p.afterimage_timer -= dt
            if p.afterimage_timer <= 0:
                p.afterimages.append([p.x, p.y, 0.25])
                p.afterimage_timer = 0.03
        else:
            speed = C.PLAYER_SPEED * mods.move
            vx, vy = mx * speed, my * speed
        for a in p.afterimages:
            a[2] -= dt
        p.afterimages = [a for a in p.afterimages if a[2] > 0]
        self._move(p, vx * dt, vy * dt)
        if p.shield:
            p.shield.life -= dt
            if p.shield.life <= 0:
                p.shield = None
        for i, slot in enumerate(b.slots):
            slot.tick(dt)
            if inp.fire[i] and slot.ready:
                self.activate(i)

    def _move(self, a: Actor, dx: float, dy: float) -> None:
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

    # ------------------------------------------------------------- abilities
    def activate(self, i: int) -> bool:
        """Use slot i. Fusion secondaries are created here only, never from other
        effects, so they cannot recurse."""
        b, p = self.build, self.player
        slot = b.slots[i]
        if not slot.trigger():
            return False
        ab = slot.ability
        shield = self._spawn_form(ab.form, ab.elements, b.slot_power(i), p.facing,
                                  enhanced=slot.enhanced, secondary=False)
        if slot.enhanced:
            for n, d in enumerate(sorted(slot.fusion_donors)):
                self._fusion(ab.form, d, n, shield)
        return True

    def _spawn_form(self, form: Form, elements, power: float, angle: float,
                    enhanced: bool = False, secondary: bool = False, life: float | None = None):
        p = self.player
        if form is Form.MELEE:
            m = C.MELEE
            reach = m["reach"] * (C.ENHANCED_REACH if enhanced else 1.0) * (1.1 if secondary else 1.0)
            half = math.radians(m["half_angle_deg"] + (15 if secondary else 0))
            self.melees.append(MeleeHit(False, p.x, p.y, angle, reach, half, power, tuple(elements),
                                        m["active"], m["active"], secondary))
        elif form is Form.RANGED:
            r = C.RANGED
            cx, cy = math.cos(angle), math.sin(angle)
            rad = r["radius"] * (1.4 if enhanced else 1.0) * (0.8 if secondary else 1.0)
            self.projectiles.append(Projectile(False, p.x + cx * 10, p.y + cy * 10,
                                               cx * r["speed"], cy * r["speed"], rad, power,
                                               tuple(elements), r["life"], secondary))
        else:
            if secondary and p.shield is not None:
                return p.shield          # a guard shield never replaces a real one
            lifetime = life if life is not None else self.build.shield_life()
            p.shield = Shield(elements[0], power, power, lifetime, lifetime, secondary)
            return p.shield
        return None

    def _fusion(self, primary: Form, donor_idx: int, n: int, shield: Shield | None) -> None:
        """Fusion table (COMBAT.md; all nine primary x donor form pairs defined):
        - defense + melee donor  -> one counter burst on the first successful block
        - defense + ranged donor -> one secondary orb on activation
        - defense + defense donor-> extra shield durability
        - offense + melee donor  -> secondary wider slash
        - offense + ranged donor -> secondary orb at a small angle offset
        - offense + defense donor-> short guard shield (never replaces an active one)
        """
        b, p = self.build, self.player
        donor = b.slots[donor_idx].ability
        power = b.donor_power(donor_idx)
        self.stats["fusion_procs"] += 1
        if primary is Form.DEFENSE and shield is not None:
            if donor.form is Form.MELEE:
                shield.counters.append((donor.elements, power))
            elif donor.form is Form.RANGED:
                self._spawn_form(Form.RANGED, donor.elements, power, p.facing, secondary=True)
            else:
                shield.durability += power
                shield.max_durability += power
            return
        if donor.form is Form.MELEE:
            self._spawn_form(Form.MELEE, donor.elements, power, p.facing, secondary=True)
        elif donor.form is Form.RANGED:
            off = math.radians(C.FUSION_SECONDARY_OFFSET_DEG) * (1 if n == 0 else -1)
            self._spawn_form(Form.RANGED, donor.elements, power, p.facing + off, secondary=True)
        else:
            self._spawn_form(Form.DEFENSE, donor.elements, power, p.facing, secondary=True,
                             life=C.FUSION_GUARD_LIFE)

    # ---------------------------------------------------------------- damage
    def damage_enemy(self, e: Enemy, amount: float, elements, secondary: bool,
                     form: Form | None) -> float:
        res = resolve_damage(amount, tuple(elements), e.affinity)
        hx, hy = e.x, e.y - (30 if e.guardian else 18)
        if res.immune:
            self.stats["immune_hits"] += 1
            self.popup(hx, hy, "IMMUNE", C.TEXT_DIM)
            return 0.0
        e.hp -= res.total
        e.flash = 0.1
        self.stats["damage_dealt"] += res.total
        if res.critical:
            self.stats["crits"] += 1
            self.popup(hx, hy, f"CRIT {res.total:.0f}", C.GOLD, big=True)
            self.favor("crit")
        else:
            self.popup(hx, hy, f"{res.total:.0f}", C.TEXT)
        if secondary:
            self.favor("fusion_hit")
        elif form is Form.MELEE:
            self.favor("melee_hit")
        if e.hp <= 0:
            self.stats["kills"] += 1
            self.essence(C.ESSENCE_KILL)
            if self.build.siphon:
                self.player.hp = min(self.build.max_hp, self.player.hp + C.SIPHON_HEAL)
            self.shake = max(self.shake, 3.0 if not e.guardian else 8.0)
        return res.total

    def hit_player(self, amount: float, elements) -> str:
        """Resolve a hostile effect touching the player. Returns dodged/ignored/blocked/hit."""
        p = self.player
        if p.iframes > 0:
            if not p.dodge_credited:
                p.dodge_credited = True
                self.stats["dodges"] += 1
                self.popup(p.x, p.y - 26, "DODGE", C.SCISSORS_COL)
                self.favor("dodge")
            return "dodged"
        if p.hit_iframes > 0:
            return "ignored"
        if p.shield is not None:
            s = p.shield
            res = resolve_shield(amount, tuple(elements), s.affinity, s.durability)
            s.durability = res.durability
            if res.meaningful:
                self.stats["blocks"] += 1
                if s.favor_blocks < C.FAVOR_BLOCKS_PER_SHIELD:
                    s.favor_blocks += 1
                    self.favor("block")
                if s.counters and not s.counter_used:
                    s.counter_used = True
                    for elems, power in s.counters:
                        self.blasts.append(Blast(False, p.x, p.y, 48, power, elems, True))
            if res.absorbed == 0 and res.immune_blocked > 0:
                self.popup(p.x, p.y - 30, "IMMUNE", C.TEXT)
            else:
                self.popup(p.x, p.y - 30, f"BLOCK {res.absorbed:.0f}", C.TEXT_DIM)
            if res.broken:
                p.shield = None
                self.popup(p.x, p.y - 40, "BREAK", C.HOSTILE)
            if res.overflow > 0:
                self._damage_body(res.overflow)
                return "hit"
            return "blocked"
        self._damage_body(resolve_damage(amount, tuple(elements), None).total)
        return "hit"

    def _damage_body(self, amount: float) -> None:
        p = self.player
        p.hp -= amount
        p.hit_iframes = C.HIT_IFRAMES
        p.flash = 0.15
        self.stats["damage_taken"] += amount
        self.popup(p.x, p.y - 26, f"-{amount:.0f}", C.HP_COL, big=True)
        self.shake = max(self.shake, 5.0)
        if p.hp <= 0:
            p.hp = 0
            self.phase = "defeat"

    # --------------------------------------------------------------- effects
    def _update_effects(self, dt: float) -> None:
        p = self.player
        active = [e for e in self.enemies if e.active]
        for m in self.melees:
            m.life -= dt
            if not m.hostile:          # player slashes follow the player
                m.x, m.y = p.x, p.y
            for e in active:
                if e.id in m.hit_ids or e.hp <= 0:
                    continue
                if self._in_arc(m, e.x, e.y, e.hurt):
                    m.hit_ids.add(e.id)
                    dealt = self.damage_enemy(e, m.damage, m.elements, m.secondary, Form.MELEE)
                    if dealt > 0 and not e.guardian:
                        e.kx, e.ky = math.cos(m.angle) * 140, math.sin(m.angle) * 140
        self.melees = [m for m in self.melees if m.life > 0]

        solids = self.solids
        for pr in self.projectiles:
            pr.life -= dt
            pr.x += pr.vx * dt
            pr.y += pr.vy * dt
            if pr.life <= 0 or any(r.contains(pr.x, pr.y) for r in solids):
                pr.dead = True
                continue
            if pr.hostile:
                if p.id not in pr.hit_ids and circles_overlap(pr.x, pr.y, pr.radius, p.x, p.y, p.hurt):
                    pr.hit_ids.add(p.id)
                    if self.hit_player(pr.damage, pr.elements) != "dodged":
                        pr.dead = True
                    if self.phase == "defeat":
                        return
            else:
                for e in active:
                    if e.hp > 0 and e.id not in pr.hit_ids and circles_overlap(
                            pr.x, pr.y, pr.radius, e.x, e.y, e.hurt):
                        pr.hit_ids.add(e.id)
                        self.damage_enemy(e, pr.damage, pr.elements, pr.secondary, Form.RANGED)
                        pr.dead = True
                        break
        self.projectiles = [pr for pr in self.projectiles if not pr.dead]

        for bl in self.blasts:
            bl.life -= dt
            if bl.resolved:
                continue
            bl.resolved = True       # one damage resolution per activation per target
            if bl.hostile:
                if circles_overlap(bl.x, bl.y, bl.radius, p.x, p.y, p.hurt):
                    self.hit_player(bl.damage, bl.elements)
                    if self.phase == "defeat":
                        return
            else:
                for e in active:
                    if e.hp > 0 and circles_overlap(bl.x, bl.y, bl.radius, e.x, e.y, e.hurt):
                        self.damage_enemy(e, bl.damage, bl.elements, bl.secondary, None)
        self.blasts = [bl for bl in self.blasts if bl.life > 0]

    @staticmethod
    def _in_arc(m: MeleeHit, x: float, y: float, r: float) -> bool:
        dx, dy = x - m.x, y - m.y
        d = math.hypot(dx, dy)
        if d > m.reach + r:
            return False
        if d <= r:
            return True
        # widen the arc by the target radius's angular size
        slack = math.asin(min(1.0, r / d))
        return angle_diff(math.atan2(dy, dx), m.angle) <= m.half_angle + slack

    # --------------------------------------------------------------- enemies
    def _update_enemy(self, e: Enemy, dt: float) -> None:
        if e.hp <= 0:
            return
        if e.spawn_timer > 0:
            e.spawn_timer -= dt
            return
        e.flash = max(0.0, e.flash - dt)
        if e.kx or e.ky:
            self._move(e, e.kx * dt, e.ky * dt)
            decay = max(0.0, 1 - 8 * dt)
            e.kx *= decay
            e.ky *= decay
            if abs(e.kx) + abs(e.ky) < 5:
                e.kx = e.ky = 0.0
        if e.guardian:
            self._update_guardian(e, dt)
            return
        p, st = self.player, e.stats
        dx, dy = p.x - e.x, p.y - e.y
        dist = math.hypot(dx, dy)
        ux, uy = norm(dx, dy)
        if e.state in ("spawning", "chase"):
            e.state = "chase"
            e.attack_cd -= dt
            mvx = mvy = 0.0
            if e.affinity is Element.PAPER:
                if dist < st["keep_away"]:
                    mvx, mvy = -ux, -uy
                elif dist > st["attack_range"] * 0.9:
                    mvx, mvy = ux, uy
                else:  # strafe
                    mvx, mvy = -uy * 0.5, ux * 0.5
            elif dist > st["attack_range"] * 0.75:
                mvx, mvy = ux, uy
            ox, oy = e.x, e.y
            self._move(e, mvx * e.speed * dt, mvy * e.speed * dt)
            if (mvx or mvy) and math.hypot(e.x - ox, e.y - oy) < e.speed * dt * 0.3:
                e.stuck += dt
                if e.stuck > 0.4:   # sidestep around obstacles
                    self._move(e, -uy * e.speed * dt * 2, ux * e.speed * dt * 2)
            else:
                e.stuck = 0.0
            if dist <= st["attack_range"] and e.attack_cd <= 0:
                e.state, e.timer, e.aim = "windup", st["windup"], (ux, uy)
        elif e.state == "windup":
            e.timer -= dt
            if e.timer <= 0:
                self._enemy_attack(e)
        elif e.state == "lunge":
            e.timer -= dt
            self._move(e, e.aim[0] * st["lunge_speed"] * dt, e.aim[1] * st["lunge_speed"] * dt)
            if not e.lunge_hit and circles_overlap(e.x, e.y, e.hurt + 4, p.x, p.y, p.hurt):
                e.lunge_hit = True        # one resolution per lunge
                self.hit_player(st["damage"], (e.affinity,))
            if e.timer <= 0:
                e.state, e.timer = "recover", st["recover"]
        elif e.state == "recover":
            e.timer -= dt
            if e.timer <= 0:
                e.state = "chase"
                e.attack_cd = self.rng.uniform(0.2, 0.7)

    def _enemy_attack(self, e: Enemy) -> None:
        st = e.stats
        if e.affinity is Element.ROCK:
            self.blasts.append(Blast(True, e.x, e.y, st["slam_radius"], st["damage"], (e.affinity,)))
            self.shake = max(self.shake, 2.0)
            e.state, e.timer = "recover", st["recover"]
        elif e.affinity is Element.PAPER:
            sp = st["orb_speed"]
            self.projectiles.append(Projectile(True, e.x + e.aim[0] * 10, e.y + e.aim[1] * 10,
                                               e.aim[0] * sp, e.aim[1] * sp, st["orb_radius"],
                                               st["damage"], (e.affinity,), 3.0))
            e.state, e.timer = "recover", st["recover"]
        else:
            e.state, e.timer, e.lunge_hit = "lunge", st["lunge_time"], False

    def _update_guardian(self, e: Enemy, dt: float) -> None:
        g, p = e.stats, self.player
        # Affinity rotation keeps the fight elemental; validated loadouts always
        # have an element that damages the current affinity.
        e.shift_timer -= dt
        if e.next_affinity is None and e.shift_timer <= g["shift_warning"]:
            e.next_affinity = self.rng.choice([x for x in ELEMENTS if x is not e.affinity])
        if e.shift_timer <= 0:
            e.affinity = e.next_affinity or e.affinity
            e.next_affinity = None
            e.shift_timer = g["shift_every"]
            self.popup(e.x, e.y - 44, f"SHIFT: {e.affinity.value.upper()}", C.GOLD, big=True)
        dx, dy = p.x - e.x, p.y - e.y
        dist = math.hypot(dx, dy)
        ux, uy = norm(dx, dy)
        enraged = e.hp < e.max_hp * 0.5
        if e.state in ("spawning", "chase"):
            e.state = "chase"
            e.attack_cd -= dt
            if dist > 120:
                self._move(e, ux * e.speed * dt, uy * e.speed * dt)
            elif dist < 70:
                self._move(e, -ux * e.speed * dt * 0.5, -uy * e.speed * dt * 0.5)
            if e.attack_cd <= 0:
                e.attack = "slam" if dist < g["slam_radius"] + 30 else "burst"
                e.state = "windup"
                e.timer = g["slam_windup"] if e.attack == "slam" else g["burst_windup"]
        elif e.state == "windup":
            e.timer -= dt
            if e.timer <= 0:
                if e.attack == "slam":
                    self.blasts.append(Blast(True, e.x, e.y, g["slam_radius"], g["slam_damage"],
                                             (e.affinity,)))
                    self.shake = max(self.shake, 5.0)
                else:
                    n = g["burst_orbs"]
                    base = self.rng.uniform(0, math.tau)
                    for k in range(n):
                        a = base + math.tau * k / n
                        self.projectiles.append(Projectile(
                            True, e.x + math.cos(a) * 18, e.y + math.sin(a) * 18,
                            math.cos(a) * g["orb_speed"], math.sin(a) * g["orb_speed"], 5.0,
                            g["burst_damage"], (e.affinity,), 3.5))
                e.state, e.timer = "recover", g["recover"] * (0.6 if enraged else 1.0)
        elif e.state == "recover":
            e.timer -= dt
            if e.timer <= 0:
                e.state, e.attack_cd = "chase", self.rng.uniform(0.3, 0.9)

    def _separate(self) -> None:
        """Bodies never deal contact damage; they just push apart (no spawn-overlap hits)."""
        p = self.player
        live = [e for e in self.enemies if e.hp > 0 and e.spawn_timer <= 0]
        for i, a in enumerate(live):
            dx, dy = a.x - p.x, a.y - p.y
            d = math.hypot(dx, dy)
            mind = a.collider + p.collider
            if d < mind:
                ux, uy = norm(dx, dy) if d > 1e-6 else (1.0, 0.0)
                self._move(a, ux * (mind - d), uy * (mind - d))
            for b in live[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy)
                mind = a.collider + b.collider
                if d < mind:
                    ux, uy = norm(dx, dy) if d > 1e-6 else (0.0, 1.0)
                    push = (mind - d) / 2
                    self._move(a, -ux * push, -uy * push)
                    self._move(b, ux * push, uy * push)

    # ------------------------------------------------------------- testing
    def debug_clear_enemies(self) -> None:
        """Test helper: kill every enemy in the current wave (used by tests only)."""
        for e in self.enemies:
            e.hp = 0
        self.enemies = []
