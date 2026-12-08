"""Combat-rhythm metrics for V3 vs V3.1 (headless, deterministic).

Version-agnostic: it only uses Arena, Command, Loadout, RivalController and
config, which exist in both builds, so the SAME seeded matchups (both side
assignments) can be run against the unchanged V3 tree and the current tree:

    python prototype_v3/tools/rhythm_metrics.py                    # current tree
    python prototype_v3/tools/rhythm_metrics.py --root <V3 checkout>

Reports wins/losses/draws/timeouts, duration, action counts, whiffs,
blocks/parries/guard breaks, the share of time spent neutral vs committed,
the share of weapon hits that land from behind the defender, how fast
fighters orbit each other at close range, and a 'hold movement + repeat
attack' diagnostic script against every personality. AI-vs-AI numbers are
not a human balance measurement.
"""
from __future__ import annotations

import argparse
import itertools
import math
import os
import sys
from collections import Counter


def load(root: str | None):
    if root:
        sys.path.insert(0, os.path.abspath(root))
    else:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
    from prototype_v3 import config as C
    from prototype_v3.equipment import Loadout
    from prototype_v3.rival import PERSONALITIES, RivalController
    from prototype_v3.sim import Arena, Command
    return C, Loadout, PERSONALITIES, RivalController, Arena, Command


class Spammer:
    """Diagnostic script: hold movement toward the foe and repeat attack."""

    def __init__(self, Command):
        self.Command = Command
        self.t = 0.0

    def command(self, view, dt):
        self.t += dt
        me, foe = view.me, view.foes[0]
        dx, dy = foe.x - me.x, foe.y - me.y
        d = math.hypot(dx, dy) or 1.0
        press = int(self.t / 0.1) != int((self.t - dt) / 0.1)
        return self.Command(move=(dx / d, dy / d), aim=(foe.x, foe.y), attack=press)


def run(C, Loadout, Arena, Command, ctrls, weapons, seed, max_time):
    arena = Arena((Loadout.of(weapons[0]), Loadout.of(weapons[1])), seed=seed, pillars=True)
    m = Counter()
    prev_ang = None
    t = 0.0
    while not arena.done and t < max_time:
        cmds = {i: ctrls[i].command(arena.view(i), C.SIM_DT) for i in (0, 1)}
        arena.step(C.SIM_DT, cmds)
        t += C.SIM_DT
        a, b = arena.fighters
        dist = math.hypot(a.x - b.x, a.y - b.y)
        m["dist_sum"] += dist
        m["steps"] += 1
        ang = math.atan2(b.y - a.y, b.x - a.x)
        if prev_ang is not None and dist < 80:
            m["orbit_sum"] += abs((ang - prev_ang + math.pi) % (2 * math.pi) - math.pi) / C.SIM_DT
            m["orbit_steps"] += 1
        prev_ang = ang
        for f in arena.fighters:
            st = f.state
            if st.startswith("weapon") or st.startswith("spell"):
                m["committed"] += 1
            elif st in ("stagger", "hitstun"):
                m["stunned"] += 1
            else:
                m["neutral"] += 1
        for ev in arena.drain_events():
            m["ev_" + ev.kind] += 1
            if ev.kind == "hit" and ev.get("kind") == "weapon":
                d, att = ev["fighter"], ev["attacker"]
                to_att = math.atan2(att.y - d.y, att.x - d.x)
                diff = abs((to_att - d.facing + math.pi) % (2 * math.pi) - math.pi)
                m["weapon_hits"] += 1
                m["rear_hits"] += diff > math.pi / 2
    if not arena.done:
        m["timeout"] += 1
    elif arena.winner in (0, 1):
        m[f"win{arena.winner}"] += 1
    else:
        m["draw"] += 1
    m["time"] += t
    m["duels"] += 1
    for f in arena.fighters:
        for k in ("attacks", "whiffs", "blocks", "parries", "guard_breaks", "dashes", "casts",
                  "interrupts", "hits"):
            m["s_" + k] += f.stats.get(k, 0)
    return m


def summary(m: Counter) -> dict:
    n = max(1, m["duels"])
    fsteps = max(1, m["neutral"] + m["committed"] + m["stunned"])
    return dict(
        duels=m["duels"], win0=m["win0"], win1=m["win1"], draws=m["draw"], timeouts=m["timeout"],
        avg_time=round(m["time"] / n, 1),
        attacks_per_duel=round(m["s_attacks"] / n, 1),
        whiff_rate=round(m["s_whiffs"] / max(1, m["ev_swing"]), 3),
        hits=m["s_hits"], blocks=m["s_blocks"], parries=m["s_parries"],
        guard_breaks=m["s_guard_breaks"], dashes=m["s_dashes"], casts=m["s_casts"],
        interrupts=m["s_interrupts"],
        neutral_share=round(m["neutral"] / fsteps, 3),
        committed_share=round(m["committed"] / fsteps, 3),
        stunned_share=round(m["stunned"] / fsteps, 3),
        rear_hit_share=round(m["rear_hits"] / max(1, m["weapon_hits"]), 3),
        mean_distance=round(m["dist_sum"] / max(1, m["steps"]), 1),
        orbit_rad_per_s=round(m["orbit_sum"] / max(1, m["orbit_steps"]), 3),
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="tree containing prototype_v3 (default: this one)")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--max-time", type=float, default=90.0)
    args = ap.parse_args(argv)
    C, Loadout, PERS, Rival, Arena, Command = load(args.root)
    weapons = ("swift", "heavy")
    total = Counter()
    by_weapon = Counter()
    for (wa, pa), (wb, pb) in itertools.product(itertools.product(weapons, PERS), repeat=2):
        for s in range(1, args.seeds + 1):
            ctrls = [Rival(0, s * 2 + 1, pa), Rival(1, s * 2 + 2, pb)]
            m = run(C, Loadout, Arena, Command, ctrls, (wa, wb), s, args.max_time)
            total.update(m)
            if wa != wb:
                w = (wa, wb)[0] if m["win0"] else (wa, wb)[1] if m["win1"] else None
                if w:
                    by_weapon[w] += 1
    print("AI duel matrix (all personality x weapon pairs, both sides, seeds 1..%d):" % args.seeds)
    for k, v in summary(total).items():
        print(f"  {k:18s} {v}")
    print(f"  mixed-weapon wins  swift {by_weapon['swift']}  heavy {by_weapon['heavy']}")
    print("Diagnostic: scripted 'hold move toward foe + repeat attack' (fid 0) vs rival (fid 1):")
    for w in weapons:
        for p in PERS:
            agg = Counter()
            for s in range(1, args.seeds + 1):
                agg.update(run(C, Loadout, Arena, Command, [Spammer(Command), Rival(1, s * 2 + 2, p)],
                               (w, w), s, args.max_time))
            sm = summary(agg)
            print(f"  spam/{w:5s} vs {p:9s}: spammer wins {sm['win0']}/{sm['duels']}  "
                  f"rival wins {sm['win1']}  draws {sm['draws']}  timeouts {sm['timeouts']}  "
                  f"whiff_rate {sm['whiff_rate']}  rear_hits {sm['rear_hit_share']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
