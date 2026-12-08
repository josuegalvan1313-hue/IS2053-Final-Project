"""Scripted pilot for headless expeditions and the `--autoplay` demo.

It uses only normal game mechanics through the public InputState / Run APIs
(no stat edits). It is deliberately simple and is NOT evidence that combat is
enjoyable or that a human can win: it reacts to telegraphs instantly.

  bot_input(run) -> InputState   one decision per simulation step
  bot_overlay(run) -> None       resolves reward / relic / rank_up / shop / forge
  simulate(covenant, seed, limit, shop=True) -> Run   full headless expedition
  python -m prototype.autoplay --seeds 5            batch report
"""
from __future__ import annotations

import math
from collections import deque

from . import config as C
from . import economy as E
from .rules import COVENANTS, Covenant, Form, default_loadout, resolve_hit
from .world import InputState, circle_rect_overlap, norm

CELL = 8


# ------------------------------------------------------------------ pathing
def _clear_line(world, x0, y0, x1, y1, r=9.0) -> bool:
    d = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(d / 4))
    solids = world.solids
    for k in range(steps + 1):
        t = k / steps
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        if any(circle_rect_overlap(x, y, r, s) for s in solids):
            return False
    return True


def _bfs(world, start, goal):
    w, h = C.LOGICAL_W // CELL, C.LOGICAL_H // CELL
    solids = world.solids

    def free(c):
        x, y = c[0] * CELL + CELL / 2, c[1] * CELL + CELL / 2
        return 0 <= c[0] < w and 0 <= c[1] < h and not any(
            circle_rect_overlap(x, y, 8.5, s) for s in solids)
    prev = {start: None}
    q = deque([start])
    while q:
        c = q.popleft()
        if c == goal:
            break
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (c[0] + dx, c[1] + dy)
            if n not in prev and (n == goal or free(n)):
                prev[n] = c
                q.append(n)
    if goal not in prev:
        return []
    path, c = [], goal
    while c is not None and c != start:
        path.append(c)
        c = prev[c]
    return path[::-1]


def _steer(run, tx, ty, force_path: bool = False):
    world = run.world
    p = world.player
    if not force_path and _clear_line(world, p.x, p.y, tx, ty):
        return norm(tx - p.x, ty - p.y)
    goal = (int(tx // CELL), int(ty // CELL))
    cache = getattr(run, "_bot_path", None)
    if cache is None or cache[0] != goal or cache[3] is not world or world.time - cache[1] > 0.3:
        cache = (goal, world.time, _bfs(world, (int(p.x // CELL), int(p.y // CELL)), goal), world)
        run._bot_path = cache
    path = cache[2]
    if not path:
        return norm(tx - p.x, ty - p.y)
    for cx, cy in reversed(path[:12]):
        wx, wy = cx * CELL + CELL / 2, cy * CELL + CELL / 2
        if _clear_line(world, p.x, p.y, wx, wy, 7.5):
            return norm(wx - p.x, wy - p.y)
    cx, cy = path[0]
    return norm(cx * CELL + CELL / 2 - p.x, cy * CELL + CELL / 2 - p.y)


# ------------------------------------------------------------------ combat
def _value(slot, enemy) -> float:
    st = slot.item.stage(0, slot.enhanced)
    return resolve_hit(st["power"], slot.item.elements, enemy.affinity,
                       opening=enemy.opening > 0).total


def _threat(world):
    """Direction away from the most urgent telegraphed danger, or None."""
    p = world.player
    for e in world.enemies:
        if not e.active:
            continue
        for t in e.tele:
            prog = t.get("progress", 0)
            if prog < 0.55:
                continue
            x, y, r = t.get("x", e.x), t.get("y", e.y), t.get("r", 40)
            reach = max(r, t.get("length", 0)) + 22
            if math.hypot(p.x - x, p.y - y) < reach:
                return norm(p.x - x, p.y - y) if (p.x, p.y) != (x, y) else (1.0, 0.0)
    for g in world.glyphs:
        if g.hostile and not g.fired and g.delay < 0.35 and \
                math.hypot(p.x - g.x, p.y - g.y) < g.radius + 10:
            return norm(p.x - g.x, p.y - g.y) if (p.x, p.y) != (g.x, g.y) else (1.0, 0.0)
    for b in world.bolts:
        if b.hostile and math.hypot(b.x - p.x, b.y - p.y) < 36:
            vx, vy = norm(b.vx, b.vy)
            return (-vy, vx)
    for f in world.fields:
        if f.hostile and f.kind == "zone" and math.hypot(p.x - f.x0, p.y - f.y0) < f.radius + 8:
            return norm(p.x - f.x0, p.y - f.y0)
    return None


def bot_input(run) -> InputState:
    world = run.world
    p = world.player
    slots = world.build.slots
    if run.phase in ("explore", "hub"):
        target = None
        for pk in world.pickups:
            target = pk
            break
        if target is not None:
            near = math.hypot(target.x - p.x, target.y - p.y) < 20
            return InputState(move=_steer(run, target.x, target.y), aim=(target.x, target.y),
                              interact=near and not target.auto)
        d = world.layout.door
        return InputState(move=_steer(run, d.x + 10, d.y + d.h / 2), aim=(d.x, d.y))
    active = [e for e in world.enemies if e.active]
    if not active:
        return InputState(move=_steer(run, 320, 190) if math.hypot(320 - p.x, 190 - p.y) > 20
                          else (0.0, 0.0))

    def score(e):
        best = max((_value(s, e) for s in slots if s.item.offensive), default=0)
        return math.hypot(e.x - p.x, e.y - p.y) / (1 + best)
    target = min(active, key=score)
    dx, dy = target.x - p.x, target.y - p.y
    dist = math.hypot(dx, dy)
    ux, uy = norm(dx, dy)
    useful = sorted((s for s in slots if s.item.offensive and _value(s, target) > 0),
                    key=lambda s: -_value(s, target))
    ready = [s for s in useful if s.ready] or useful
    best = ready[0] if ready else None
    want = 110 if (best is None or best.item.form is Form.RANGED) else 20 + target.hurt
    guarded = target.guard > 0 and target.opening <= 0
    front = math.cos(target.facing) * (p.x - target.x) + math.sin(target.facing) * (p.y - target.y)
    if not world.los(p.x, p.y, target.x, target.y):
        move = _steer(run, target.x, target.y, force_path=True)
    elif guarded and front > 0:
        # flank a guarding foe: head for a point behind it
        bx = target.x - math.cos(target.facing) * (want * 0.6 + 20)
        by = target.y - math.sin(target.facing) * (want * 0.6 + 20)
        move = _steer(run, bx, by)
    elif dist > want + 12:
        move = (ux, uy)
    elif dist < want - 12:
        move = (-ux, -uy)
    else:
        move = (-uy, ux)
    press = [False, False, False]
    dash = False
    danger = _threat(world)
    if danger is not None:
        ward = next((s for s in slots if s.item.form is Form.DEFENSE and s.ready), None)
        if ward is not None and not p.wards:
            press[ward.index] = True
        elif not p.wards:
            dash = True
        move = danger
    elif best is not None:
        s = best
        reach_ok = s.item.form is Form.RANGED or dist < 34 + target.hurt
        if reach_ok and world.los(p.x, p.y, target.x, target.y) and not (guarded and front > 0):
            press[s.index] = True
    return InputState(move=move, aim=(target.x, target.y), press=tuple(press), dash=dash)


# ------------------------------------------------------------------ overlays
def bot_overlay(run, shop: bool = True) -> None:
    ph = run.phase
    if ph == "reward":
        kinds = [r.kind for r in run.rewards]
        pick = next((i for i, k in enumerate(kinds) if k == "fuse"), None)
        if pick is None:
            pick = next((i for i, k in enumerate(kinds) if k == "temper"), 0)
        if not run.choose_reward(pick):
            run.skip_reward()
    elif ph == "rank_up":
        run.confirm_rank()
    elif ph == "relic":
        _, item = run.relic.payload
        for slot in (0, 1, 2):
            if E.relic_problem(run.build, item, run.relic.payload[0], slot) is None:
                run.claim_relic(slot)
                return
        if not run.claim_relic(None)[0]:
            run.leave_relic()
    elif ph == "shop":
        if shop:
            for i, off in enumerate(run.offers):
                if off.sold or off.price > run.build.gold:
                    continue
                for slot in (0, 1):
                    if not E.placement_problems(run.build, off.item, slot):
                        run.buy(i, slot)
                        break
                break
        run.close_overlay()
    elif ph == "forge":
        run.close_overlay()


def simulate(covenant: Covenant, seed: int, limit: float = 900.0, shop: bool = True):
    from .expedition import Run
    run = Run(covenant, default_loadout(covenant), seed=seed)
    visited = set()
    t = 0.0
    while t < limit and run.phase not in ("victory", "defeat"):
        if run.phase in ("reward", "relic", "rank_up", "shop", "forge"):
            bot_overlay(run, shop)
            continue
        if run.phase == "hub" and shop and "merchant" not in visited:
            m = next(s for s in run.world.stations if s.kind == "merchant")
            p = run.player
            if math.hypot(m.x - p.x, m.y - p.y) < 20:
                visited.add("merchant")
                run.update(C.SIM_DT, InputState(interact=True))
            else:
                run.update(C.SIM_DT, InputState(move=_steer(run, m.x, m.y)))
            t += C.SIM_DT
            continue
        run.update(C.SIM_DT, bot_input(run))
        t += C.SIM_DT
    return run


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m prototype.autoplay")
    ap.add_argument("--seeds", type=int, default=5)
    args = ap.parse_args(argv)
    for cov in COVENANTS:
        runs = [simulate(cov, s) for s in range(1, args.seeds + 1)]
        wins = sum(r.phase == "victory" for r in runs)
        rooms = [r.room_index + 1 for r in runs]
        times = [round(r.time) for r in runs]
        taken = [round(r.stats["damage_taken"]) for r in runs]
        extra = [r.build.rank if r.build.blessed else len(r.build.relics_claimed) for r in runs]
        print(f"{cov.value:9s} victories {wins}/{len(runs)}  rooms {rooms}  sim s {times}  "
              f"dmg taken {taken}  {'rank' if cov is not Covenant.UNBLESSED else 'relics'} {extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
