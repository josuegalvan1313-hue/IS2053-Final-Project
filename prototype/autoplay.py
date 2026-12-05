"""A simple scripted pilot that drives a Run through the public InputState API.

Used by headless smoke tests and the optional `--autoplay` demo. It uses only
normal game mechanics (no stat edits) and is deliberately simple. It is NOT
evidence of human playtesting.
"""
from __future__ import annotations

import math
from collections import deque

from . import config as C
from .rules import Element, Form, multiplier
from .world import InputState, Run, circle_rect_overlap, norm

CELL = 8


def _slot_value(slot, affinity) -> float:
    return sum(multiplier(el, affinity) for el in slot.ability.elements)


def _clear_line(run: Run, x0, y0, x1, y1, r=9.0) -> bool:
    d = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(d / 4))
    solids = run.solids
    for k in range(steps + 1):
        t = k / steps
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        if any(circle_rect_overlap(x, y, r, s) for s in solids):
            return False
    return True


def _steer(run: Run, tx: float, ty: float) -> tuple[float, float]:
    """Direction toward (tx, ty), routing around pillars with a cached grid BFS."""
    p = run.player
    if _clear_line(run, p.x, p.y, tx, ty):
        return norm(tx - p.x, ty - p.y)
    cache = getattr(run, "_bot_path", None)
    goal = (int(tx // CELL), int(ty // CELL))
    if cache is None or cache[0] != goal or run.time - cache[1] > 0.3:
        cache = (goal, run.time, _bfs(run, (int(p.x // CELL), int(p.y // CELL)), goal))
        run._bot_path = cache
    path = cache[2]
    if not path:
        return norm(tx - p.x, ty - p.y)
    # aim at the furthest visible waypoint
    for cx, cy in reversed(path[:12]):
        wx, wy = cx * CELL + CELL / 2, cy * CELL + CELL / 2
        if _clear_line(run, p.x, p.y, wx, wy, 7.5):
            return norm(wx - p.x, wy - p.y)
    cx, cy = path[0]
    return norm(cx * CELL + CELL / 2 - p.x, cy * CELL + CELL / 2 - p.y)


def _bfs(run: Run, start, goal):
    w, h = C.LOGICAL_W // CELL, C.LOGICAL_H // CELL
    solids = run.solids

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


def bot_input(run: Run) -> InputState:
    p = run.player
    if run.phase == "explore":
        d = run.room.door
        return InputState(move=_steer(run, d.x + 10, d.y + d.h / 2), aim=(d.x, d.y))
    active = [e for e in run.enemies if e.active]
    if not active:
        cx, cy = 320, 190
        return InputState(move=_steer(run, cx, cy) if math.hypot(cx - p.x, cy - p.y) > 20
                          else (0.0, 0.0))
    slots = run.build.slots

    def score(e):
        best = max((_slot_value(s, e.affinity) for s in slots if s.ability.offensive), default=0)
        return math.hypot(e.x - p.x, e.y - p.y) / (0.25 + best)
    target = min(active, key=score)
    dx, dy = target.x - p.x, target.y - p.y
    dist = math.hypot(dx, dy)
    ux, uy = norm(dx, dy)
    useful = [s for s in slots if s.ability.offensive and _slot_value(s, target.affinity) > 0]
    ranged_ok = any(s.ability.form is Form.RANGED for s in useful)
    want = 95 if ranged_ok else 22 + target.hurt
    if not _clear_line(run, p.x, p.y, target.x, target.y, 4):
        move = _steer(run, target.x, target.y)
    elif dist > want + 10:
        move = (ux, uy)
    elif dist < want - 10:
        move = (-ux, -uy)
    else:
        move = (-uy, ux)       # circle-strafe
    dash = False
    threatened = False
    for e in active:
        if e.state == "windup" and e.timer < 0.3:
            ex, ey = p.x - e.x, p.y - e.y
            danger = (e.stats.get("slam_radius", 0) + 25) if (e.affinity is Element.ROCK
                                                               or e.guardian) else 140
            if math.hypot(ex, ey) < danger:
                move = norm(ex - ey * 0.6, ey + ex * 0.6)
                dash = threatened = True
    for pr in run.projectiles:
        if pr.hostile and math.hypot(pr.x - p.x, pr.y - p.y) < 34:
            vx, vy = norm(pr.vx, pr.vy)
            move = (-vy, vx)
            dash = threatened = True
            break
    shield_ready = any(s.ability.form is Form.DEFENSE and s.ready for s in slots)
    if threatened and (shield_ready or run.player.shield):
        dash = False           # prefer blocking (exercises Kharos favor) over dodging
        if run.player.shield:
            move = (0.0, 0.0)  # hold ground behind the shield
    fire = []
    for s in slots:
        if s.ability.form is Form.DEFENSE:
            fire.append(threatened)
        elif s.ability.form is Form.MELEE:
            fire.append(_slot_value(s, target.affinity) > 0 and dist < 40 + target.hurt)
        else:
            fire.append(_slot_value(s, target.affinity) > 0)
    # An enhanced slot with fusion donors is worth casting even if its own element is weak.
    if slots[C.ENHANCED_SLOT].fusion_donors and slots[C.ENHANCED_SLOT].ability.offensive:
        fire[C.ENHANCED_SLOT] = fire[C.ENHANCED_SLOT] or dist < 120
    return InputState(move=move, aim=(target.x, target.y), fire=tuple(fire), dash=dash)


def simulate(allegiance, seed: int, limit: float = 600.0) -> Run:
    """Play one headless run with the scripted pilot (picks the first reward card)."""
    from .rules import DEFAULT_LOADOUTS
    run = Run(allegiance, DEFAULT_LOADOUTS[allegiance], seed=seed)
    t = 0.0
    while t < limit and run.phase not in ("victory", "defeat"):
        if run.phase in ("reward", "forbidden"):
            run.choose_reward(0) or run.skip_reward()
            continue
        run.update(C.SIM_DT, bot_input(run))
        t += C.SIM_DT
    return run


def main(argv=None) -> int:
    """`python -m prototype.autoplay --seeds 10`: batch report, no window."""
    import argparse
    from .rules import ALLEGIANCES
    ap = argparse.ArgumentParser(prog="python -m prototype.autoplay")
    ap.add_argument("--seeds", type=int, default=5)
    args = ap.parse_args(argv)
    for alleg in ALLEGIANCES:
        runs = [simulate(alleg, s) for s in range(1, args.seeds + 1)]
        wins = sum(r.phase == "victory" for r in runs)
        evo = sum(r.build.evolved or r.build.forbidden_taken for r in runs)
        times = [round(r.time) for r in runs]
        taken = [round(r.stats["damage_taken"]) for r in runs]
        print(f"{alleg.value:9s} victories {wins}/{len(runs)}  evolved/forbidden {evo}/{len(runs)}"
              f"  sim seconds {times}  damage taken {taken}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
