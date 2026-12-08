"""PKG-002 enemy groups (no pygame).

Data: content/enemy_groups.json, keyed by existing ordinary encounter id.
Encounters without an entry (and every boss/final encounter) keep the legacy
single rival. Nothing here reads or edits map geometry beyond the encounter's
own zone rectangle and the world's existing solids.

  * `group_for(enc)`      validated member list or None (legacy 1v1)
  * `build_roster(...)`   ordered (enemy_id, tier) list, bounded by max_total
  * `make_enemy(...)`     Fighter with tier HP and label (elites: full AI)
  * `spawn_points(...)`   deterministic legal spawn positions inside the zone
  * `pace(...)`           normal-tier personality: slower decisions, longer lag
  * `AttackBudget`        at most N enemies in a committed windup/active at once,
                          rotating fairly; never cancels an action in progress
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from . import config as C
from . import content, gear
from .geometry import circle_rect_overlap
from .world import make_fighter

ATTACK_SLOTS = 2              # simultaneous committed enemy attacks/casts
ALLY_SPACING = 30.0           # normals keep this much room from allies (move nudge)
ENGAGE_SLOTS = 3              # foes allowed to close in; the rest wait on a ring
WAIT_RADIUS = 100.0
SPAWN_MARGIN = 20.0
SPAWN_PLAYER_MIN = 80.0
SPAWN_STEP = 12.0


@lru_cache(maxsize=None)
def data() -> dict:
    d = content._load("enemy_groups")
    validate(d)
    return d


def validate(d: dict) -> None:
    lim = d["limits"]
    known = {e["id"]: e for f in content.floors() for e in f.get("encounters", [])}
    for eid, g in d["encounters"].items():
        enc = known.get(eid)
        if enc is None:
            raise ValueError(f"enemy_groups: unknown encounter {eid}")
        if enc.get("boss") or enc.get("final"):
            raise ValueError(f"enemy_groups: {eid} is a boss encounter (bosses stay 1v1)")
        total = 0
        for m in g["members"]:
            if m["enemy"] not in content.campaign()["enemies"] or m["tier"] not in d["tiers"]:
                raise ValueError(f"enemy_groups: bad member in {eid}")
            if int(m["count"]) < 1:
                raise ValueError(f"enemy_groups: bad count in {eid}")
            total += int(m["count"])
        if total > lim["max_total"]:
            raise ValueError(f"enemy_groups: {eid} exceeds max_total")


def group_for(enc: dict):
    if enc.get("boss") or enc.get("final"):
        return None
    g = data()["encounters"].get(enc["id"])
    return g["members"] if g else None


def build_roster(members) -> list[tuple[str, str]]:
    """Elites first (they carry the encounter), then normals, in data order."""
    out = []
    for tier_first in ("elite", "normal"):
        for m in members:
            if m["tier"] == tier_first:
                out += [(m["enemy"], m["tier"])] * int(m["count"])
    for m in members:                       # any other declared tier
        if m["tier"] not in ("elite", "normal"):
            out += [(m["enemy"], m["tier"])] * int(m["count"])
    return out[:data()["limits"]["max_total"]]


def make_enemy(eid: str, tier: str, x: float, y: float):
    e = content.enemy(eid)
    t = data()["tiers"][tier]
    ov = t.get("overrides", {}).get(eid, {})
    weapon = ov.get("weapon", e["weapon"])
    hp = round(float(ov.get("hp", e["hp"] * float(t.get("hp_multiplier", 1.0)))), 1)
    name = e["name"] if tier == "normal" else f"{t.get('label', tier.title())} {e['name']}"
    f = make_fighter(1, 1, name, gear.build_loadout(weapon, "kite", ("bolt", "glyph")), x, y,
                     hp=hp)
    f.enemy_id = eid
    f.tier = tier
    f.elite = tier == "elite"
    f.personality = ov.get("personality", e.get("personality", "duelist"))
    return f


def spawn_points(world, n: int, zone, avoid, seed: int, collider=C.COLLIDER_R,
                 min_player: float = SPAWN_PLAYER_MIN) -> list:
    """Up to n legal points inside `zone`: not in any solid, inside the zone margin,
    at least SPAWN_PLAYER_MIN from `avoid` (preferring the far side) and spaced
    from each other and from live fighters. Deterministic for a seed."""
    zx, zy, zw, zh = zone
    cands = []
    y = zy + SPAWN_MARGIN
    while y <= zy + zh - SPAWN_MARGIN:
        x = zx + SPAWN_MARGIN
        while x <= zx + zw - SPAWN_MARGIN:
            cands.append((x, y))
            x += SPAWN_STEP
        y += SPAWN_STEP
    rng = random.Random(seed)
    rng.shuffle(cands)
    ax, ay = avoid
    cands.sort(key=lambda c: -min(math.hypot(c[0] - ax, c[1] - ay), 220.0))
    solids = world.walls + world.obstacles + [b.rect for b in world.barriers]
    taken = [(f.x, f.y, f.collider) for f in world.fighters if not f.ko]
    out = []
    for cx, cy in cands:
        if len(out) >= n:
            break
        if math.hypot(cx - ax, cy - ay) < min_player:
            continue
        if any(circle_rect_overlap(cx, cy, collider + 2, r) for r in solids):
            continue
        if any(math.hypot(cx - tx, cy - ty) < collider + tr + 10 for tx, ty, tr in taken):
            continue
        out.append((cx, cy))
        taken.append((cx, cy, collider))
    return out


def pace(personality: dict) -> dict:
    """Normal tier: the same personality, decided more slowly and less sharply."""
    p = dict(personality)
    lo, hi = p["interval"]
    p["interval"] = (lo * 1.8, hi * 1.8)
    p["lag"] = p["lag"] + 0.08
    p["aggression"] = p["aggression"] * 0.75
    p["parry_skill"] = p["parry_skill"] * 0.5
    p["spell_use"] = p["spell_use"] * 0.6
    p["combo"] = min(p["combo"], 2)
    return p


def committed(f) -> bool:
    a = f.action
    return a is not None and a.phase in ("windup", "active")


class AttackBudget:
    """Bounded attack-start permission for groups. Enemies already committed keep
    their action; new starts are allowed only while fewer than `slots` are committed.
    The order in which waiting enemies may start rotates every step (fairness)."""

    def __init__(self, slots: int = ATTACK_SLOTS):
        self.slots = slots
        self.turn = 0

    def filter(self, enemies, cmds: dict) -> None:
        busy = sum(1 for f in enemies if committed(f))
        n = len(enemies)
        if n == 0:
            return
        self.turn = (self.turn + 1) % n
        order = enemies[self.turn:] + enemies[:self.turn]
        for f in order:
            cmd = cmds.get(f.fid)
            if committed(f):
                continue
            wants = (cmd is not None and (cmd.attack or any(cmd.spell))) or \
                f.buffer is not None
            if not wants:
                continue
            if busy < self.slots:
                busy += 1
            else:                                   # no start this step: drop the press
                if cmd is not None:                 # (and an older buffered one) instead
                    cmd.attack = False              # of queuing it behind the budget
                    cmd.spell = (False, False)
                f.buffer = None


def ally_nudge(f, allies, move):
    """Normals step away from allies closer than ALLY_SPACING (visible positions)."""
    mx, my = move
    for a in allies:
        if a is f or a.ko:
            continue
        dx, dy = f.x - a.x, f.y - a.y
        d = math.hypot(dx, dy)
        if 1e-6 < d < ALLY_SPACING:
            w = (ALLY_SPACING - d) / ALLY_SPACING
            mx += dx / d * w
            my += dy / d * w
    n = math.hypot(mx, my)
    return (mx / n, my / n) if n > 1.0 else (mx, my)


def engaged(enemies, player) -> set:
    """fids of the ENGAGE_SLOTS foes closest to the player (elites always engage)."""
    order = sorted(enemies, key=lambda f: (not getattr(f, "elite", False),
                                           math.hypot(f.x - player.x, f.y - player.y), f.fid))
    return {f.fid for f in order[:ENGAGE_SLOTS]}


def hold_back(f, player, cmd) -> None:
    """A waiting foe circles at WAIT_RADIUS instead of entering melee; it may still
    cast (the attack budget applies). Visible positions only."""
    dx, dy = f.x - player.x, f.y - player.y
    d = math.hypot(dx, dy) or 1.0
    ux, uy = dx / d, dy / d
    radial = 1.0 if d < WAIT_RADIUS else (-0.6 if d > WAIT_RADIUS + 40 else 0.0)
    side = 0.6 if f.fid % 2 else -0.6
    mx, my = ux * radial - uy * side, uy * radial + ux * side
    n = math.hypot(mx, my) or 1.0
    cmd.move = (mx / n, my / n)
    cmd.attack = False
    cmd.guard = cmd.guard and d < WAIT_RADIUS
