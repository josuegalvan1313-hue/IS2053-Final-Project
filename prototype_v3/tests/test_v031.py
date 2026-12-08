"""V0.3.1: dedicated regressions for review findings V3-R01..R05 and measurable
rhythm/spacing properties (reach bands, whiff recovery, facing commitment,
gaps between light hits)."""
import math
import os

import pytest

from prototype_v3 import config as C
from prototype_v3.equipment import HEAVY_BLADE, SWIFT_BLADE, Loadout
from prototype_v3.sim import Arena, Command

DT = C.SIM_DT


def arena(w0="swift", w1="swift", x0=300.0, x1=330.0):
    a = Arena((Loadout.of(w0), Loadout.of(w1)), seed=1, pillars=False)
    a.fighters[0].x, a.fighters[0].y = x0, 190
    a.fighters[1].x, a.fighters[1].y = x1, 190
    return a


def face(a):
    f0, f1 = a.fighters
    return {0: Command(aim=(f1.x, f1.y)), 1: Command(aim=(f0.x, f0.y))}


def run(a, seconds, override=None):
    for _ in range(int(round(seconds / DT))):
        cmds = face(a)
        for fid, c in (override or {}).items():
            cmds[fid] = c(a) if callable(c) else c
        a.step(DT, cmds)


def kinds(a):
    return [e.kind for e in a.events]


# ============================================================ V3-R01 simultaneous contact
@pytest.mark.parametrize("first", [0, 1])
def test_r01_simultaneous_swings_trade_in_either_insertion_order(first):
    a = arena()
    order = (first, 1 - first)
    for fid in order:                       # both start the same stage in the same step
        o = a.fighters[1 - fid]
        a.step(DT, {fid: Command(aim=(o.x, o.y), attack=True)})
    # align both actions exactly, then let them connect in the same step
    a.fighters[order[1]].action.t = a.fighters[order[0]].action.t
    run(a, 0.3)
    dmg = SWIFT_BLADE.stages[0].damage
    assert [f.hp for f in a.fighters] == [C.HP - dmg, C.HP - dmg]   # a trade, not list order


def test_r01_simultaneous_lethal_contact_is_a_draw():
    a = arena()
    for f in a.fighters:
        f.hp = 5
    a.step(DT, {0: Command(aim=(330, 190), attack=True), 1: Command(aim=(300, 190), attack=True)})
    run(a, 0.3)
    assert a.done and a.winner == -1 and all(f.ko for f in a.fighters)
    assert [e for e in a.events if e.kind == "round_over"][0]["winner"] == -1


def test_r01_swing_cancelled_in_an_earlier_step_never_resolves():
    a = arena(x1=330)
    a.step(DT, {1: Command(aim=(300, 190), attack=True)})
    run(a, SWIFT_BLADE.stages[0].windup - 0.04)
    a.resolve_hit(a.fighters[0], a.fighters[1], "glyph", 30, 0, 300, 190)   # interrupt fid 1
    assert a.fighters[1].action is None
    run(a, 0.3)
    assert a.fighters[0].hp == C.HP and not a.swings


def test_r01_armoured_heavy_and_swift_trade_both_land():
    a = arena("heavy", "swift", 300, 330)
    a.step(DT, {0: Command(aim=(330, 190), attack=True), 1: Command(aim=(300, 190), attack=True)})
    h, s = a.fighters
    h.action.t = HEAVY_BLADE.stages[0].windup - 0.02      # both become active in one step
    s.action.t = SWIFT_BLADE.stages[0].windup - 0.02
    run(a, 0.4)
    assert s.hp == C.HP - HEAVY_BLADE.stages[0].damage          # heavy landed
    assert h.hp == C.HP - SWIFT_BLADE.stages[0].damage          # swift landed too (trade)
    assert "armor" in kinds(a)                                    # heavy swing not interrupted


def test_r01_parry_still_beats_a_swing():
    a = arena()
    a.step(DT, {0: Command(aim=(330, 190), attack=True)})
    run(a, 0.1)
    run(a, 0.3, {1: Command(aim=(300, 190), guard=True)})
    assert "parry" in kinds(a) and a.fighters[1].hp == C.HP and a.fighters[0].exposed


# ============================================================ V3-R02 final-stage buffering
@pytest.mark.parametrize("weapon", ["swift", "heavy"])
@pytest.mark.parametrize("phase", ["windup", "active"])
def test_r02_single_press_during_final_stage_gives_one_fresh_stage(weapon, phase):
    a = arena(weapon, "swift", 300, 600)                       # out of reach: whiffs
    f = a.fighters[0]
    w = f.loadout.weapon
    starts = []
    # walk the combo to its final stage with one press per stage
    for i in range(len(w.stages) - 1):
        a.step(DT, {0: Command(aim=(600, 190), attack=True)})
        while f.action is None or f.action.stage_index != i + 1:
            a.step(DT, {0: Command(aim=(600, 190), attack=f.action is not None
                                   and f.action.phase == "recovery")})
    assert f.action.stage_index == len(w.stages) - 1
    while f.action.phase != phase:
        a.step(DT, {0: Command(aim=(600, 190))})
    a.step(DT, {0: Command(aim=(600, 190), attack=True)})      # exactly ONE press, no mashing
    for _ in range(int(3.0 / DT)):
        a.step(DT, {0: Command(aim=(600, 190))})
    starts = [e["stage"] for e in a.events if e.kind == "attack_start"]
    assert starts[-1] == 0 and starts.count(0) == 2             # one fresh stage 0, only one
    assert f.buffer is None


def test_r02_buffer_is_bounded_after_the_action_ends():
    a = arena(x1=600)
    f = a.fighters[0]
    f.spell_cd = [9.0, 9.0]
    a.step(DT, {0: Command(aim=(600, 190), attack=True)})
    a.step(DT, {0: Command(aim=(600, 190), spell=(True, False))})   # impossible spell press
    run(a, 1.0)
    assert f.action is None and f.buffer is None


# ============================================================ V3-R03 / R04 (app input)
@pytest.fixture
def app():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from prototype_v3.app import App
    ap = App(seed=1)
    ap.frame(1 / 60, [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0,
                                         unicode="", scancode=0)])
    ap.controllers = {}                     # passive rival for input tests
    yield ap, pygame
    pygame.quit()


def _key(pg, k, down=True):
    return pg.event.Event(pg.KEYDOWN if down else pg.KEYUP, key=k, mod=0, unicode="", scancode=0)


def _mouse(pg, b, down=True):
    return pg.event.Event(pg.MOUSEBUTTONDOWN if down else pg.MOUSEBUTTONUP, button=b, pos=(0, 0))


@pytest.mark.parametrize("device", ["mouse", "shift", "k"])
def test_r03_guard_tap_within_one_short_frame_still_guards_and_parries(app, device):
    ap, pg = app
    ap.frame(1 / 60, [])
    if device == "mouse":
        evs = [_mouse(pg, 3), _mouse(pg, 3, False)]
    else:
        k = pg.K_LSHIFT if device == "shift" else pg.K_k
        evs = [_key(pg, k), _key(pg, k, False)]
    steps = ap.steps_run
    ap.frame(C.SIM_DT * 0.25, evs)              # down+up before any simulation step
    assert ap.steps_run == steps
    ap.frame(C.SIM_DT * 1.5, [])                # first step consumes the tap
    f = ap.arena.fighters[0]
    assert f.guarding and f.parry_timer > 0
    for _ in range(30):                         # the tap never sticks
        ap.frame(1 / 60, [])
    assert not f.guarding


def test_r03_guard_tap_does_not_bypass_parry_cooldown(app):
    ap, pg = app
    f = ap.arena.fighters[0]
    ap.frame(1 / 60, [_mouse(pg, 3), _mouse(pg, 3, False)])
    assert f.parry_timer > 0
    for _ in range(12):
        ap.frame(1 / 60, [])
    ap.frame(1 / 60, [_mouse(pg, 3), _mouse(pg, 3, False)])   # second tap inside cooldown
    assert f.guarding and f.parry_timer == 0


def test_r04_releasing_one_guard_key_keeps_guarding_while_another_is_held(app):
    ap, pg = app
    f = ap.arena.fighters[0]
    ap.frame(1 / 60, [_key(pg, pg.K_LSHIFT), _key(pg, pg.K_k)])
    for _ in range(20):
        ap.frame(1 / 60, [])
    ap.frame(1 / 60, [_key(pg, pg.K_LSHIFT, False)])
    for _ in range(20):
        ap.frame(1 / 60, [])
    assert ap.guard_key and f.guarding
    ap.frame(1 / 60, [_key(pg, pg.K_k, False)])
    for _ in range(20):
        ap.frame(1 / 60, [])
    assert not ap.guard_key and not f.guarding


# ============================================================ V3-R05 draws in reporting
def test_r05_duel_reports_draws_and_totals_add_up(monkeypatch):
    from prototype_v3 import duel
    r = duel.run_duel("swift", "swift", "duelist", "duelist", seed=1, max_time=0.05)
    assert r["timeout"] and not r["draw"] and r["winner"] is None
    orig_step = Arena.step

    def lethal_trade(self, dt, commands):
        for f in self.fighters:
            f.hp = 0.0
            f.ko = True
        return orig_step(self, dt, commands)
    monkeypatch.setattr(Arena, "step", lethal_trade)
    r = duel.run_duel("swift", "heavy", "duelist", "warden", seed=2, max_time=5)
    assert r["draw"] and r["winner"] is None and not r["timeout"]
    lines = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: lines.append(" ".join(map(str, a))))
    duel.main(["--seeds", "1", "--max-time", "1"])
    total = lines[-1]
    assert "draws 64" in total and "timeouts 0" in total


# ============================================================ rhythm and spacing
def test_reach_bands_are_measurably_different():
    for weapon, lo, hi in (("swift", 30, 46), ("heavy", 50, 64)):
        hit_at = []
        for gap in range(20, 80, 2):
            a = arena(weapon, "swift", 300, 300 + gap)
            a.step(DT, {0: Command(aim=(300 + gap, 190), attack=True)})
            run(a, 0.7, {1: Command(aim=(300, 190))})
            if a.fighters[1].hp < C.HP:
                hit_at.append(gap)
        assert lo <= max(hit_at) <= hi, (weapon, max(hit_at))


def test_empty_swing_is_observable_and_adds_recovery():
    for w in (SWIFT_BLADE, HEAVY_BLADE):
        a = arena(w.key, "swift", 300, 600)
        a.step(DT, {0: Command(aim=(600, 190), attack=True)})
        st = w.stages[0]
        run(a, st.windup + st.active + st.recovery + 0.02)
        f = a.fighters[0]
        assert "whiff" in kinds(a) and f.stats["whiffs"] == 1
        assert f.action is not None and f.action.phase == "recovery"   # still recovering
        run(a, st.whiff_recovery + 0.02)
        assert f.action is None


def test_windup_turning_is_rate_limited_and_active_is_locked():
    a = arena("heavy", "swift", 300, 345)
    a.step(DT, {0: Command(aim=(345, 190), attack=True)})
    f = a.fighters[0]
    start = f.facing
    run(a, 0.1, {0: Command(aim=(300, 100))})                    # aim swings 90 degrees
    assert abs(f.facing - start) == pytest.approx(HEAVY_BLADE.stages[0].track * 0.1, abs=0.03)
    while f.action.phase == "windup":
        a.step(DT, {0: Command(aim=(300, 100))})
    locked = f.facing
    run(a, 0.1, {0: Command(aim=(300, 300))})                    # active/recovery: no turning
    assert f.facing == locked


def test_stepping_back_out_of_heavy_reach_during_its_windup_makes_it_whiff():
    a = arena("heavy", "swift", 300, 345)
    a.step(DT, {0: Command(aim=(345, 190), attack=True)})
    run(a, HEAVY_BLADE.stages[0].windup + 0.2, {1: Command(move=(1, 0), aim=(300, 190))})
    assert a.fighters[1].hp == C.HP and "whiff" in kinds(a)


def test_idle_facing_is_free():
    a = arena()
    a.step(DT, {0: Command(aim=(300, 100))})
    assert a.fighters[0].facing == pytest.approx(-math.pi / 2)


def test_light_hits_leave_a_gap_to_answer():
    """After a Swift cut lands, the defender is free (dash/guard) before the next cut
    can connect: no stun-lock from light hits."""
    a = arena("swift", "swift", 300, 328)
    f0, f1 = a.fighters
    a.step(DT, {0: Command(aim=(328, 190), attack=True)})
    hit_t = None
    for _ in range(int(1.5 / DT)):
        a.step(DT, {0: Command(aim=(f1.x, f1.y), attack=True), 1: Command(aim=(f0.x, f0.y))})
        if hit_t is None and f1.hp < C.HP:
            hit_t = a.time
        if hit_t is not None and f1.hitstun <= 0:
            free_t = a.time
            break
    nxt = SWIFT_BLADE.stages[1]
    min_gap = SWIFT_BLADE.stages[0].recovery * C.CANCEL_POINT + nxt.windup + 0.001
    assert free_t - hit_t < min_gap                 # stun ends before the next cut can land


def test_dash_cooldown_and_slower_movement_from_v031():
    assert C.SPEED == 135.0 and C.DASH_COOLDOWN == 1.2 and C.PARRY_STAGGER == 0.5
    a = arena(x1=600)
    run(a, 1.0, {0: Command(move=(0, 1))})
    assert a.fighters[0].y - 190 == pytest.approx(min(C.SPEED, 344 - 8 - 190), rel=0.05)


def test_spammer_diagnostic_is_not_a_win_button_vs_a_passive_guarding_parrier():
    """Rule-level check independent of AI tuning: holding attack into a defender that
    simply raises its guard at the attacker's windup gets parried and punished."""
    a = arena("swift", "swift", 300, 330)
    f0, f1 = a.fighters
    for i in range(int(4.0 / DT)):
        g = f0.action is not None and f0.action.phase == "windup" and f0.action.t > 0.08
        att1 = f0.exposed
        a.step(DT, {0: Command(move=(1, 0), aim=(f1.x, f1.y), attack=i % 12 == 0),
                    1: Command(aim=(f0.x, f0.y), guard=g and not f1.guarding, attack=att1)})
        if a.done:
            break
    assert f1.hp > f0.hp


# ============================================================ presentation hit-stop
def _spectate(pygame, hitstop: bool, target_steps: int):
    from prototype_v3.app import App
    ap = App(seed=3)
    ap.mode = 1                               # spectator: two rivals
    ap.start_round()
    ap.hitstop_enabled = hitstop
    frames, max_stop = 0, 0.0
    while ap.steps_run < target_steps and frames < 20000 and not ap.arena.done:
        ap.frame(1 / 60, [])
        max_stop = max(max_stop, ap.hitstop)
        frames += 1
    return ap, frames, max_stop


def test_hitstop_is_bounded_and_does_not_change_simulation_results():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    on, f_on, stop = _spectate(pygame, True, 900)
    a_on = (on.steps_run, [(round(f.x, 3), round(f.y, 3), round(f.hp, 3)) for f in on.arena.fighters])
    pygame.quit()
    off, f_off, _ = _spectate(pygame, False, on.steps_run)
    a_off = (off.steps_run, [(round(f.x, 3), round(f.y, 3), round(f.hp, 3))
                             for f in off.arena.fighters])
    pygame.quit()
    assert a_on == a_off                     # identical fixed-step sequence and state
    assert 0 < stop <= 0.10                  # it froze, but briefly
    assert f_on > f_off                      # wall-clock frames were spent in hit-stop
