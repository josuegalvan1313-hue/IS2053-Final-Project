"""Rival AI: fairness, determinism, bounded decisions, duel outcomes, behaviour."""
import copy
import dataclasses
import inspect
import itertools
import math
import random

from prototype_v3 import config as C
from prototype_v3.duel import run_duel
from prototype_v3.equipment import Loadout
from prototype_v3.rival import PERSONALITIES, RivalController
from prototype_v3.sim import Arena, ArenaView, Command, FighterView

DT = C.SIM_DT


def make_arena(wa="swift", wb="swift", seed=1, pillars=True):
    return Arena((Loadout.of(wa), Loadout.of(wb)), seed=seed, pillars=pillars)


# ------------------------------------------------------------------ interface / fairness
def test_interface_and_personalities():
    assert len(PERSONALITIES) >= 3
    for name in PERSONALITIES:
        c = RivalController(1, seed=3, personality=name)
        cmd = c.command(make_arena().view(1), DT)
        assert isinstance(cmd, Command)
    assert RivalController(1, personality="nope").personality == "duelist"
    params = list(inspect.signature(RivalController.command).parameters)
    assert params == ["self", "view", "dt"]          # no arena / opponent input access


def test_views_carry_no_hidden_input():
    hidden = {"buffer", "dash_buffer", "command", "combo_window", "combo_next", "parry_cd"}
    for cls in (ArenaView, FighterView):
        assert not hidden & {f.name for f in dataclasses.fields(cls)}


def test_command_unchanged_when_only_opponent_buffer_differs():
    """Snapshots that differ ONLY in the opponent's hidden input state give the
    rival identical views and identical commands."""
    arena = make_arena(seed=5)
    ctrls = [RivalController(0, 3, "berserker"), RivalController(1, 9, "duelist")]
    checked = 0
    for i in range(int(12 / DT)):
        if arena.done:
            break
        if i % 37 == 0:
            twin = copy.deepcopy(arena)
            f = twin.fighters[0]
            f.buffer = ("spell1", 0.2) if f.buffer is None else None
            f.dash_buffer = 0.2 - f.dash_buffer
            twin_ctrl = copy.deepcopy(ctrls[1])
            v1, v2 = arena.view(1), twin.view(1)
            assert v1 == v2
            assert copy.deepcopy(ctrls[1]).command(v1, DT) == twin_ctrl.command(v2, DT)
            checked += 1
        arena.step(DT, {k: ctrls[k].command(arena.view(k), DT) for k in (0, 1)})
    assert checked > 5


def test_perception_lag_delays_reaction_to_foe_movement():
    a = make_arena(pillars=False)
    c = RivalController(1, seed=2, personality="duelist")
    lag = PERSONALITIES["duelist"]["lag"]
    for _ in range(60):                                # settle history
        c.command(a.view(1), DT)
    old = (a.fighters[0].x, a.fighters[0].y)
    a.fighters[0].x, a.fighters[0].y = 150.0, 80.0     # foe teleports (test-only)
    aims = []
    for k in range(int((lag + 0.4) / DT)):
        cmd = c.command(a.view(1), DT)
        aims.append((k * DT, cmd.aim))
    early = [aim for t, aim in aims if t < lag - 2 * DT and aim is not None]
    assert early and all(aim == old for aim in early)
    assert aims[-1][1] == (150.0, 80.0)


def test_decisions_are_rate_limited_and_presses_only_on_decisions():
    a = make_arena(seed=4)
    c = RivalController(1, seed=4, personality="berserker")
    lo = PERSONALITIES["berserker"]["interval"][0]
    ticks, last_decisions = [], c.decisions
    prev = None
    for i in range(int(20 / DT)):
        cmd = c.command(a.view(1), DT)
        decided = c.decisions != last_decisions
        last_decisions = c.decisions
        if decided:
            ticks.append(i * DT)
        else:
            assert not (cmd.attack or cmd.dash or any(cmd.spell))
            if prev is not None:
                assert (cmd.move, cmd.guard, cmd.aim) == (prev.move, prev.guard, prev.aim)
        prev = cmd
        a.step(DT, {1: cmd, 0: Command(aim=(a.fighters[1].x, a.fighters[1].y))})
        if a.done:
            break
    gaps = [b - x for x, b in zip(ticks, ticks[1:])]
    assert gaps and min(gaps) >= lo - DT - 1e-9


# ------------------------------------------------------------------ determinism / reset
def test_duel_is_deterministic_for_a_seed():
    r1 = run_duel("swift", "heavy", "duelist", "warden", seed=7, record_events=True)
    r2 = run_duel("swift", "heavy", "duelist", "warden", seed=7, record_events=True)
    assert r1["log"] == r2["log"] and r1["winner"] == r2["winner"] and r1["hp"] == r2["hp"]


def _log(arena, ctrls, seconds=30.0):
    out = []
    t = 0.0
    while not arena.done and t < seconds:
        arena.step(DT, {i: ctrls[i].command(arena.view(i), DT) for i in (0, 1)})
        t += DT
        out += [(round(arena.time, 4), e.kind) for e in arena.drain_events()]
    return out


def test_reset_matches_a_fresh_controller():
    used = [RivalController(0, 11, "arcanist"), RivalController(1, 12, "warden")]
    arena = make_arena("heavy", "swift", seed=3)
    _log(arena, used, 10.0)
    for c in used:
        c.reset()
    arena.reset()
    again = _log(arena, used)
    fresh_arena = make_arena("heavy", "swift", seed=3)
    fresh = _log(fresh_arena, [RivalController(0, 11, "arcanist"),
                               RivalController(1, 12, "warden")])
    assert again == fresh


# ------------------------------------------------------------------ outcomes
def _sweep():
    pers = list(PERSONALITIES)
    out = []
    for seed, (wa, wb), (pa, pb) in itertools.product(
            (1, 2), itertools.product(("swift", "heavy"), repeat=2),
            [(p, q) for p in pers for q in pers if p <= q]):
        out.append(((wa, wb, pa, pb, seed), run_duel(wa, wb, pa, pb, seed, max_time=90.0)))
    return out


SWEEP = None


def sweep():
    global SWEEP
    if SWEEP is None:
        SWEEP = _sweep()
    return SWEEP


def test_ai_duels_end_by_ko_and_both_sides_can_win():
    res = sweep()
    kos = sum(r["winner"] is not None for _, r in res)
    # Observed in development: 192/192 KOs in the full CLI matrix; assert >= 90%.
    assert kos / len(res) >= 0.9, (kos, len(res))
    wins = {0: 0, 1: 0}
    for _, r in res:
        if r["winner"] is not None:
            wins[r["winner"]] += 1
    assert wins[0] > 0 and wins[1] > 0
    for _, r in res:
        if not r["timeout"]:
            assert min(r["hp"]) == 0.0          # decided by ordinary damage (KO)


def test_every_personality_wins_somewhere():
    winners = set()
    for (wa, wb, pa, pb, _), r in sweep():
        if r["winner"] == 0:
            winners.add(pa)
        elif r["winner"] == 1:
            winners.add(pb)
    assert winners == set(PERSONALITIES)


def test_rivals_use_guard_parry_spells_and_dash():
    total = {"block": 0, "parry": 0, "cast": 0, "dash": 0, "interrupted": 0}
    for _, r in sweep():
        for (kind, _fid), n in r["events"].items():
            if kind in total:
                total[kind] += n
    assert total["block"] + total["parry"] > 0
    assert total["parry"] > 0 and total["cast"] > 0 and total["dash"] > 0


def test_rival_dashes_out_of_glyphs_sometimes():
    """Event-based: count dashes started while standing in an armed enemy glyph."""
    escapes = 0
    for seed in range(1, 9):
        arena = make_arena("swift", "heavy", seed=seed)
        ctrls = [RivalController(0, seed, "arcanist"), RivalController(1, seed + 50, "duelist")]
        t = 0.0
        while not arena.done and t < 60:
            arena.step(DT, {i: ctrls[i].command(arena.view(i), DT) for i in (0, 1)})
            t += DT
            for ev in arena.drain_events():
                if ev.kind == "dash":
                    f = ev["fighter"]
                    if any(not g.fired and g.team != f.team and
                           math.hypot(g.x - f.x, g.y - f.y) < g.spell.radius + 12
                           for g in arena.glyphs):
                        escapes += 1
    assert escapes > 0


def test_rival_guards_against_incoming_swings_sometimes():
    guarded = 0
    for seed in range(1, 9):
        arena = make_arena("heavy", "swift", seed=seed)
        ctrls = [RivalController(0, seed, "berserker"), RivalController(1, seed + 9, "warden")]
        t = 0.0
        while not arena.done and t < 60:
            arena.step(DT, {i: ctrls[i].command(arena.view(i), DT) for i in (0, 1)})
            t += DT
            for ev in arena.drain_events():
                if ev.kind in ("block", "parry", "guard_break") and ev.get("kind") == "weapon":
                    guarded += 1
    assert guarded > 0


def test_long_random_runs_raise_no_exceptions():
    rng = random.Random(99)
    pers = list(PERSONALITIES)
    for k in range(6):
        r = run_duel(rng.choice(("swift", "heavy")), rng.choice(("swift", "heavy")),
                     rng.choice(pers), rng.choice(pers), seed=100 + k, max_time=90.0,
                     pillars=bool(k % 2))
        assert r["time"] <= 90.0 + DT
        assert r["timeout"] or r["draw"] or r["winner"] in (0, 1)


# ------------------------------------------------------------------ V0.3.1 rhythm behaviour
def test_rival_backs_off_after_its_sequences():
    """Reset periods: after its own sequence the rival steps back to neutral spacing
    against a passive foe instead of pursuing continuously."""
    resets, dists_attack, dists_reset = 0, [], []
    for seed in range(1, 5):
        a = make_arena("swift", "swift", seed=seed, pillars=False)
        foe, me = a.fighters
        c = RivalController(1, seed, "duelist")
        for _ in range(int(12 / DT)):
            cmd = c.command(a.view(1), DT)
            a.step(DT, {0: Command(aim=(me.x, me.y)), 1: cmd})
            d = math.hypot(foe.x - me.x, foe.y - me.y)
            if c.plan == "reset":
                dists_reset.append(d)
            if cmd.attack:
                dists_attack.append(d)
            if a.done:
                break
        resets += c.reset_until > 0
    assert resets >= 3 and dists_reset and dists_attack
    assert sum(dists_reset) / len(dists_reset) > sum(dists_attack) / len(dists_attack) + 8


def _attack_rate(personality: str, recovering: bool, seeds: int = 20) -> float:
    """Share of decisions that press attack from a frozen (identical) view with the
    foe idle, or in its final-stage recovery, at the same distance."""
    presses = decisions = 0
    for k in range(seeds):
        a = make_arena("swift", "swift", seed=k, pillars=False)
        foe, me = a.fighters
        foe.x, foe.y, me.x, me.y = 300, 190, 500, 190
        if recovering:
            for _ in range(200):
                a.step(DT, {0: Command(aim=(200, 190), attack=True),
                            1: Command(aim=(foe.x, foe.y))})
                if foe.action and foe.action.stage_index == 2 and foe.action.phase == "recovery":
                    break
            assert foe.action is not None and foe.action.phase == "recovery"
        me.x, me.y = foe.x + 30, foe.y
        view = a.view(1)
        c = RivalController(1, k, personality)
        for _ in range(int(1.0 / DT)):
            n0 = c.decisions
            cmd = c.command(view, DT)
            if c.decisions != n0 and c.t > 0.3:          # after perception lag
                decisions += 1
                presses += cmd.attack
    return presses / max(1, decisions)


def test_rival_punishes_recovery_more_than_it_attacks_an_idle_foe():
    """Whiff/recovery punishing. The berserker is excluded on purpose: it attacks
    anything in reach about as eagerly (observed 0.54 recovering vs 0.70 idle)."""
    for pers in ("duelist", "warden", "arcanist"):
        rec, idle = _attack_rate(pers, True), _attack_rate(pers, False)
        assert rec > idle + 0.1, (pers, rec, idle)


def test_attack_spammer_loses_the_majority_against_every_personality():
    """Diagnostic script 'hold movement toward the foe + repeat attack' (owner's
    'just go at them') loses most seeded duels against each personality."""
    from prototype_v3.equipment import Loadout as L
    from prototype_v3.tools.rhythm_metrics import Spammer, run
    for weapon in ("swift", "heavy"):
        for pers in PERSONALITIES:
            wins = 0
            for s in (1, 2, 3):
                m = run(C, L, Arena, Command, [Spammer(Command), RivalController(1, s * 2 + 2, pers)],
                        (weapon, weapon), s, 90.0)
                wins += m["win0"]
                assert not m["timeout"]
            assert wins <= 1, (weapon, pers, wins)


def test_defence_mix_follows_personality():
    """Warden guards (blocks + parries) the most, berserker the least."""
    tot = {p: [0, 0] for p in PERSONALITIES}
    for (wa, wb, pa, pb, _), r in sweep():
        for fid, p in ((0, pa), (1, pb)):
            tot[p][0] += r["stats"][fid]["blocks"] + r["stats"][fid]["parries"]
            tot[p][1] += 1
    rate = {p: t / max(1, n) for p, (t, n) in tot.items()}
    assert rate["warden"] == max(rate.values()) and rate["berserker"] < rate["duelist"]
    blocks = sum(r["stats"][f]["blocks"] for _, r in sweep() for f in (0, 1))
    assert blocks > 0
