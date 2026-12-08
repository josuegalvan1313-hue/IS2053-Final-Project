"""Shared-rule tests for the V3 simulation (COMBAT_V03 acceptance list).

Most scenarios run in BOTH directions (fighter 0 -> 1 and 1 -> 0) to show
that human- and AI-controlled fighters obey identical rules."""
import math
import random

import pytest

from prototype_v3 import config as C
from prototype_v3.equipment import HEAVY_BLADE, SWIFT_BLADE, Loadout
from prototype_v3.sim import Arena, Command

DT = C.SIM_DT
DIRECTIONS = [(0, 1), (1, 0)]


def duel(w_att="swift", w_def="swift", att=0, gap=30.0):
    """Arena with attacker `att` at x=300 facing the defender at x=300+gap."""
    lo = [Loadout.of(w_att), Loadout.of(w_def)] if att == 0 else [Loadout.of(w_def), Loadout.of(w_att)]
    a = Arena(tuple(lo), seed=1, pillars=False)
    A, D = a.fighters[att], a.fighters[1 - att]
    A.x, A.y, D.x, D.y = 300, 190, 300 + gap, 190
    return a, A, D


def step(a, seconds=DT, cmds=None):
    for _ in range(max(1, int(round(seconds / DT)))):
        out = {}
        for f in a.fighters:
            c = (cmds or {}).get(f.fid)
            o = a.other(f)
            out[f.fid] = c(f) if callable(c) else (c or Command(aim=(o.x, o.y)))
        a.step(DT, out)


def press(a, f, **kw):
    o = a.other(f)
    a.step(DT, {f.fid: Command(aim=(o.x, o.y), **kw)})


def kinds(a):
    return [e.kind for e in a.events]


def guard_cmd(f, a):
    o = a.other(f)
    return Command(aim=(o.x, o.y), guard=True)


# ------------------------------------------------------------------ weapons
def test_swift_and_heavy_are_structurally_different():
    """V0.3.1: different reach bands, tempo, stun and miss cost (expectations updated
    from V3, where only windup ratios were checked)."""
    assert len(SWIFT_BLADE.stages) == 3 and len(HEAVY_BLADE.stages) == 2
    s, h = SWIFT_BLADE.stages[0], HEAVY_BLADE.stages[0]
    assert h.windup >= 2.5 * s.windup and h.recovery > 2 * s.recovery
    assert h.damage > 2 * s.damage and h.guard_damage > 3 * s.guard_damage
    assert min(x.reach for x in HEAVY_BLADE.stages) >= max(x.reach for x in SWIFT_BLADE.stages) + 12
    assert h.half_angle > s.half_angle
    assert h.hitstun > 2 * s.hitstun and h.whiff_recovery > s.whiff_recovery
    assert h.track < s.track                       # heavy windups track the target less


@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_weapon_hits_unguarded_target(att, dfd):
    a, A, D = duel(att=att)
    press(a, A, attack=True)
    step(a, 0.3)
    assert D.hp == C.HP - SWIFT_BLADE.stages[0].damage
    assert "hit" in kinds(a)


def test_attacks_repeat_without_generic_cooldown():
    a, A, D = duel(gap=200)               # out of reach: pure timing
    starts = []
    for i in range(int(3.0 / DT)):
        a.step(DT, {0: Command(aim=(D.x, D.y), attack=True)})   # mashing
        for e in a.drain_events():
            if e.kind == "attack_start":
                starts.append((round(a.time, 3), e["stage"]))
    stages = [s for _, s in starts]
    assert stages[:6] == [0, 1, 2, 0, 1, 2]       # combo repeats immediately after recovery
    # finite: after the last stage the full recovery must elapse before stage 0
    t_last = next(t for t, s in starts if s == 2)
    t_next = next(t for t, s in starts if s == 0 and t > t_last)
    st = SWIFT_BLADE.stages[2]
    assert t_next - t_last >= st.windup + st.active + st.recovery - 2 * DT


def test_no_infinite_chain_and_follow_up_window_expires():
    a, A, D = duel(gap=200)
    press(a, A, attack=True)
    st = SWIFT_BLADE.stages[0]
    step(a, st.windup + st.active + st.recovery + st.whiff_recovery + st.follow + 0.05)
    assert A.combo_next == 0 and A.combo_window == 0          # window expired
    press(a, A, attack=True)
    assert A.action.stage_index == 0


def test_buffered_press_executes_once_and_never_sticks():
    a, A, D = duel(gap=200)
    press(a, A, attack=True)
    press(a, A, attack=True)                     # during windup: held until the follow-up
    assert A.buffer is not None
    step(a, 0.6)
    assert [e["stage"] for e in a.events if e.kind == "attack_start"] == [0, 1]
    assert A.buffer is None                      # consumed exactly once
    a2, A2, _ = duel("heavy", gap=200)
    press(a2, A2, attack=True)
    press(a2, A2, attack=True)                   # queued during a long heavy windup
    step(a2, 2.5)
    assert [e["stage"] for e in a2.events if e.kind == "attack_start"] == [0, 1]
    a3, A3, _ = duel(gap=200)
    A3.spell_cd = [9.0, 9.0]
    press(a3, A3, spell=(True, False))           # impossible press while free
    step(a3, C.BUFFER_TIME + 0.02)
    assert A3.buffer is None                     # expires instead of sticking


@pytest.mark.parametrize("reason", ["dash", "hurt"])
def test_cancellation_releases_all_pending_state(reason):
    a, A, D = duel("heavy", gap=60)
    press(a, A, attack=True)
    press(a, A, spell=(True, False))             # buffered behind the swing
    step(a, 0.05)
    assert A.action is not None and A.buffer is not None
    if reason == "dash":
        step(a, HEAVY_BLADE.stages[0].windup + HEAVY_BLADE.stages[0].active + 0.02)
        assert A.action is not None and A.action.phase == "recovery"
        press(a, A, dash=True, move=(0, 1))
    else:
        a.resolve_hit(D, A, "weapon", 30, 5, D.x, D.y)   # above heavy armour
    assert A.action is None and A.buffer is None and A.dash_buffer == 0
    assert A.combo_window == 0 and not any(sw.owner is A for sw in a.swings)
    assert "action_cancel" in kinds(a)


def test_dash_cannot_cancel_windup_or_active():
    a, A, D = duel("heavy", gap=200)
    press(a, A, attack=True)
    press(a, A, dash=True)
    assert A.dash_time <= 0 and A.action.phase == "windup"


# ------------------------------------------------------------------ guard / parry
@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_active_guard_blocks_weapon_from_the_front_only(att, dfd):
    a, A, D = duel(att=att)
    step(a, 0.4, {D.fid: lambda f: guard_cmd(f, a)})     # parry window long gone
    press(a, A, attack=True)
    step(a, 0.3, {D.fid: lambda f: guard_cmd(f, a)})
    assert D.hp == C.HP and D.guard_meter == C.GUARD_MAX - SWIFT_BLADE.stages[0].guard_damage
    assert "block" in kinds(a)
    # from behind the guard does nothing
    b, A2, D2 = duel(att=att)
    away = (D2.x + 100, D2.y)
    step(b, 0.4, {D2.fid: Command(aim=away, guard=True)})
    press(b, A2, attack=True)
    step(b, 0.3, {D2.fid: Command(aim=away, guard=True)})
    assert D2.hp < C.HP


@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_guard_meter_exhaustion_breaks_guard_and_exposes(att, dfd):
    a, A, D = duel("heavy", att=att, gap=40)
    step(a, 0.4, {D.fid: lambda f: guard_cmd(f, a)})
    for i in range(int(4.0 / DT)):
        o = D
        a.step(DT, {A.fid: Command(aim=(o.x, o.y), attack=i % 6 == 0),
                    D.fid: guard_cmd(D, a)})
        if "guard_break" in kinds(a):
            break
    assert "guard_break" in kinds(a) and D.exposed and not D.guarding
    hp = D.hp
    a.resolve_hit(A, D, "weapon", 10, 10, A.x, A.y)
    assert D.hp == hp - 10                     # exposed: ordinary damage, cannot guard


def test_guard_meter_regenerates_after_delay():
    a, A, D = duel()
    D.guard_meter = 20
    D.guard_idle = 0.0                           # just blocked
    step(a, C.GUARD_REGEN_DELAY * 0.5)
    assert D.guard_meter == 20
    step(a, C.GUARD_REGEN_DELAY + 1.0)
    assert D.guard_meter > 40


@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_timed_parry_exposes_attacker(att, dfd):
    a, A, D = duel(att=att)
    press(a, A, attack=True)
    step(a, 0.05)                                   # raise guard just before contact
    step(a, 0.3, {D.fid: lambda f: guard_cmd(f, a)})
    assert "parry" in kinds(a) and D.hp == C.HP and D.guard_meter == C.GUARD_MAX
    assert A.exposed and A.action is None


def test_parry_window_is_short_and_not_mashable():
    a, A, D = duel()
    step(a, C.PARRY_WINDOW + 0.1, {D.fid: lambda f: guard_cmd(f, a)})
    press(a, A, attack=True)
    step(a, 0.3, {D.fid: lambda f: guard_cmd(f, a)})
    assert "block" in kinds(a) and "parry" not in kinds(a)      # too late: ordinary block
    b, A2, D2 = duel()
    press(b, D2, guard=True)
    step(b, C.GUARD_MIN_HOLD + 0.02, {D2.fid: Command()})   # tap: held for the minimum
    assert not D2.guarding
    press(b, D2, guard=True)                          # re-raise inside PARRY_COOLDOWN
    assert D2.guarding and D2.parry_timer == 0


# ------------------------------------------------------------------ spells
@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_bolt_is_guarded_but_chips_and_drains(att, dfd):
    a, A, D = duel(att=att, gap=150)
    step(a, 0.4, {D.fid: lambda f: guard_cmd(f, a)})
    press(a, A, spell=(True, False))
    step(a, 1.0, {D.fid: lambda f: guard_cmd(f, a)})
    sp = A.loadout.spells[0]
    assert D.hp == pytest.approx(C.HP - sp.damage * sp.chip)
    assert D.guard_meter == C.GUARD_MAX - sp.guard_damage
    unguarded, A2, D2 = duel(att=att, gap=150)
    press(unguarded, A2, spell=(True, False))
    step(unguarded, 1.0)
    assert D2.hp == C.HP - sp.damage


@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_glyph_ignores_guard_but_can_be_dodged(att, dfd):
    a, A, D = duel(att=att, gap=120)
    press(a, A, spell=(False, True))
    step(a, 1.4, {D.fid: lambda f: guard_cmd(f, a)})
    assert D.hp == C.HP - A.loadout.spells[1].damage
    b, A2, D2 = duel(att=att, gap=120)
    press(b, A2, spell=(False, True))
    step(b, 0.5)
    step(b, 0.6, {D2.fid: Command(move=(0, 1))})       # walk out of the telegraphed circle
    assert D2.hp == C.HP


@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_weapon_interrupts_exposed_cast(att, dfd):
    a, A, D = duel(att=att)
    press(a, D, spell=(True, False))                   # defender starts casting
    press(a, A, attack=True)
    step(a, 0.3)
    assert "interrupted" in kinds(a) and "cast" not in kinds(a)
    sp = D.loadout.spells[0]
    assert 0 < D.spell_cd[0] <= sp.cooldown * C.INTERRUPT_COOLDOWN_FRACTION
    assert not a.bolts


def test_spell_cooldowns_are_individual():
    a, A, D = duel(gap=200)
    press(a, A, spell=(True, False))
    step(a, 0.7)
    assert A.spell_cd[0] > 0 and A.spell_cd[1] == 0
    press(a, A, spell=(True, False))
    assert A.action is None                           # on cooldown: no cast
    press(a, A, spell=(False, True))
    assert A.action is not None and A.action.spell_index == 1


# ------------------------------------------------------------------ dash
@pytest.mark.parametrize("att,dfd", DIRECTIONS)
def test_dash_iframes_avoid_a_swing(att, dfd):
    a, A, D = duel("heavy", att=att, gap=35)
    press(a, A, attack=True)
    step(a, HEAVY_BLADE.stages[0].windup - 0.04)
    press(a, D, dash=True, move=(0, 0))              # dash in place-ish: rely on i-frames
    step(a, 0.2)
    assert D.hp == C.HP and "dodge" in kinds(a)


def test_dash_cooldown():
    a, A, D = duel(gap=200)
    press(a, A, dash=True, move=(0, 1))
    step(a, C.DASH_TIME + 0.02)
    press(a, A, dash=True, move=(0, 1))
    assert A.dash_time <= 0 and A.dash_cd > 0


# ------------------------------------------------------------------ symmetry / fairness
def test_damage_does_not_depend_on_target_discipline_or_loadout():
    dmg = set()
    for w in ("swift", "heavy"):
        a, A, D = duel("swift", w)
        press(a, A, attack=True)
        step(a, 0.3)
        dmg.add(C.HP - D.hp)
    assert dmg == {SWIFT_BLADE.stages[0].damage}


def test_mirror_scenario_is_identical_in_both_directions():
    results = []
    for att in (0, 1):
        a, A, D = duel("heavy", "swift", att=att, gap=36)
        script = [Command(aim=(D.x, D.y), attack=True)] + [Command(aim=(D.x, D.y))] * 200
        for c in script:
            a.step(DT, {A.fid: c, D.fid: Command(aim=(A.x, A.y), guard=True)})
        results.append((round(D.hp, 3), round(D.guard_meter, 3), round(A.hp, 3),
                        sorted(e.kind for e in a.events)))   # update order may differ
    assert results[0] == results[1]


def test_own_effects_never_hit_own_team():
    a, A, D = duel(gap=200)
    press(a, A, spell=(False, True))
    A.aim = (A.x, A.y)
    step(a, 1.5, {A.fid: Command(aim=(A.x + 1, A.y))})
    assert A.hp == C.HP


# ------------------------------------------------------------------ lifecycle
def test_reset_clears_everything():
    a, A, D = duel()
    press(a, A, attack=True)
    press(a, A, spell=(True, False))
    step(a, 0.1)
    a.resolve_hit(A, D, "weapon", 40, 0, A.x, A.y)
    a.reset()
    assert not a.swings and not a.bolts and not a.glyphs and not a.events
    for f in a.fighters:
        assert f.hp == C.HP and f.action is None and f.buffer is None and f.stagger == 0
        assert f.spell_cd == [0.0, 0.0] and f.guard_meter == C.GUARD_MAX
    assert a.winner is None and a.time == 0


def test_ko_ends_round_and_freezes():
    a, A, D = duel()
    a.resolve_hit(A, D, "weapon", 200, 0, A.x, A.y)
    step(a)
    assert a.done and a.winner == A.fid and D.ko
    t = a.time
    step(a, 0.5)
    assert a.time == t


def test_effects_are_finite_under_random_play():
    rng = random.Random(4)
    a = Arena((Loadout.of("swift"), Loadout.of("heavy")), seed=4)
    max_fx = 0
    for i in range(int(60 / DT)):
        cmds = {}
        for f in a.fighters:
            o = a.other(f)
            cmds[f.fid] = Command(move=(rng.uniform(-1, 1), rng.uniform(-1, 1)),
                                  aim=(o.x + rng.uniform(-30, 30), o.y + rng.uniform(-30, 30)),
                                  attack=rng.random() < 0.05, guard=rng.random() < 0.3,
                                  spell=(rng.random() < 0.01, rng.random() < 0.01),
                                  dash=rng.random() < 0.01)
        a.step(DT, cmds)
        a.drain_events()
        max_fx = max(max_fx, len(a.effects))
        if a.done:
            a.reset()
    assert max_fx < 12
    for f in a.fighters:
        assert f.action is None or f.action.t <= f.action.duration + DT


def test_pillars_block_swings():
    from prototype_v3.geometry import Rect
    a, A, D = duel(gap=28)
    a.pillars = [Rect(312, 170, 4, 40)]
    press(a, A, attack=True)
    step(a, 0.3)
    assert D.hp == C.HP


def test_view_hides_commands_and_buffers():
    a, A, D = duel()
    press(a, D, attack=True)
    v = a.view(A.fid)
    foe = v.foes[0]
    assert not hasattr(foe, "buffer") and not hasattr(v, "commands")
    assert foe.action_kind == "weapon" and foe.phase == "windup"
    assert math.isclose(foe.x, D.x)


def test_heavy_swing_armour_ignores_light_hits_but_not_heavy_ones():
    a, A, D = duel("heavy", gap=200)
    press(a, A, attack=True)
    step(a, 0.1)
    a.resolve_hit(D, A, "weapon", 8, 0, D.x, D.y)          # light cut: hurts, no interrupt
    assert A.hp == C.HP - 8 and A.action is not None and "armor" in kinds(a)
    a.resolve_hit(D, A, "glyph", 24, 0, D.x, D.y)          # heavy hit interrupts
    assert A.action is None and A.hitstun > 0
    b, B, E = duel("swift", gap=200)                        # swift windup has no armour
    press(b, B, attack=True)
    b.resolve_hit(E, B, "weapon", 8, 0, E.x, E.y)
    assert B.action is None
