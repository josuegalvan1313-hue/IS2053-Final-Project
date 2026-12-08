"""Headless AI-vs-AI duels (no pygame).

  run_duel(weapon_a, weapon_b, personality_a, personality_b, seed, max_time=90.0,
           pillars=True) -> dict
  python -m prototype_v3.duel --seeds N    matchup table; timeouts reported as such

Both fighters are RivalControllers issuing ordinary Commands through
Arena.step at the fixed SIM_DT. Results say nothing about human fun.
"""
from __future__ import annotations

import argparse
import itertools
from collections import Counter

from . import config as C
from .equipment import Loadout
from .rival import PERSONALITIES, RivalController
from .sim import Arena


def run_duel(weapon_a: str, weapon_b: str, personality_a: str = "duelist",
             personality_b: str = "duelist", seed: int = 0, max_time: float = 90.0,
             pillars: bool = True, record_events: bool = False) -> dict:
    arena = Arena((Loadout.of(weapon_a), Loadout.of(weapon_b)), seed=seed, pillars=pillars,
                  names=(f"{personality_a}/{weapon_a}", f"{personality_b}/{weapon_b}"))
    ctrls = [RivalController(0, seed * 2 + 1, personality_a),
             RivalController(1, seed * 2 + 2, personality_b)]
    counts: Counter = Counter()
    log = []
    t = 0.0
    while not arena.done and t < max_time:
        cmds = {i: ctrls[i].command(arena.view(i), C.SIM_DT) for i in (0, 1)}
        arena.step(C.SIM_DT, cmds)
        t += C.SIM_DT
        for ev in arena.drain_events():
            f = ev.get("fighter")
            counts[(ev.kind, f.fid if f is not None else None)] += 1
            if record_events:
                log.append((round(arena.time, 4), ev.kind, f.fid if f is not None else None))
    winner = arena.winner if arena.done and arena.winner in (0, 1) else None
    draw = arena.done and arena.winner not in (0, 1)        # both KO in the same step
    return dict(winner=winner, time=t, timeout=not arena.done, draw=draw,
                hp=tuple(round(f.hp, 1) for f in arena.fighters),
                stats=tuple(dict(f.stats) for f in arena.fighters), events=counts, log=log)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m prototype_v3.duel")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--max-time", type=float, default=90.0)
    ap.add_argument("--no-pillars", action="store_true")
    args = ap.parse_args(argv)
    weapons = ("swift", "heavy")
    pers = list(PERSONALITIES)
    total = Counter()
    print(f"{'A (fid 0)':22s} {'B (fid 1)':22s}  A-wins B-wins draws timeouts  avg-time")
    for (wa, pa), (wb, pb) in itertools.product(itertools.product(weapons, pers), repeat=2):
        res = [run_duel(wa, wb, pa, pb, s, args.max_time, not args.no_pillars)
               for s in range(1, args.seeds + 1)]
        a = sum(r["winner"] == 0 for r in res)
        b = sum(r["winner"] == 1 for r in res)
        to = sum(r["timeout"] for r in res)
        dr = sum(r["draw"] for r in res)
        assert a + b + to + dr == len(res)          # review V3-R05: every duel is accounted for
        total.update(a=a, b=b, timeout=to, draw=dr, n=len(res))
        avg = sum(r["time"] for r in res) / len(res)
        print(f"{pa + '/' + wa:22s} {pb + '/' + wb:22s}  {a:6d} {b:6d} {dr:5d} {to:8d}  "
              f"{avg:7.1f}s")
    print(f"TOTAL duels {total['n']}: fid0 wins {total['a']}, fid1 wins {total['b']}, "
          f"draws {total['draw']}, timeouts {total['timeout']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
