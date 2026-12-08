"""Covenant runtime tests: rank-specific mechanics, bounds, resets, and the rule
that actions alone never change the covenant rank."""
import random

import pytest

from prototype import config as C
from prototype.covenant_runtime import (ANCHOR_MAX, ECHO_MAX, RESOLVE_MAX, RESOLVE_PER_WARD,
                                        KharosRuntime, Runtime, SythRuntime, VeyraRuntime,
                                        make_runtime)
from prototype.rules import Build, Covenant, Element, Form, Item, default_loadout
from prototype.world import InputState, World, make_layout

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS
DT = C.SIM_DT


def make_world(cov, rank=0, items=None):
    b = Build.new(cov, items or default_loadout(cov))
    b.rank = rank                                   # tests only: ranks normally come from milestones
    rt = make_runtime(b)
    w = World(b, random.Random(3), make_layout(random.Random(3), 0, "hub"), runtime=rt)
    w.player.x, w.player.y = 200.0, 190.0
    return w, rt


def dummy(w, aff, dx=22.0, dy=0.0):
    e = w.spawn_enemy("dummy", aff, w.player.x + dx, w.player.y + dy)
    e.spawn_timer = 0
    return e


def step(w, seconds, aim=None, **kw):
    aim = aim or (w.player.x + 100, w.player.y)
    for _ in range(int(round(seconds / DT))):
        w.update(DT, InputState(aim=aim, **kw))


def press(w, slot, aim=None):
    p = [False, False, False]
    p[slot] = True
    w.update(DT, InputState(aim=aim or (w.player.x + 100, w.player.y), press=tuple(p)))


def tags_of(effects):
    out = set()
    for e in effects:
        out |= set(getattr(e, "tags", set()) or set())
    return out


def all_effects(w):
    return list(w.strikes) + list(w.bolts) + list(w.glyphs) + list(w.fields)


def wait_recovery(w, aim, limit=1.0):
    """Step until a NEW action (not the one currently running) reaches recovery."""
    old = w.player.action.act.id if w.player.action is not None else None
    for _ in range(int(limit / DT)):
        a = w.player.action
        if a is not None and a.phase == "recovery" and a.act.id != old:
            return
        if a is not None and a.act.id == old and a.phase == "recovery" and w.player.buffer is None:
            return
        w.update(DT, InputState(aim=aim))


def collect_tags(w):
    seen = set()
    w.on("action_active", lambda w_, ev: seen.update(ev["action"].tags))
    w.on("tick", lambda w_, ev: seen.update(tags_of(all_effects(w_))))
    return seen


# ==========================================================================
# Factory / Unblessed
# ==========================================================================
def test_make_runtime_dispatch():
    for cov, cls in ((Covenant.KHAROS, KharosRuntime), (Covenant.VEYRA, VeyraRuntime),
                     (Covenant.SYTH, SythRuntime), (Covenant.UNBLESSED, Runtime)):
        assert type(make_runtime(Build.new(cov, default_loadout(cov)))) is cls


def test_unblessed_runtime_is_inert():
    w, rt = make_world(Covenant.UNBLESSED)
    e = dummy(w, SCISSORS)
    hooks_before = {k: len(v) for k, v in w.hooks.items()}
    assert hooks_before == {}                        # registers nothing
    press(w, 0, (e.x, e.y))
    step(w, 0.6, (e.x, e.y))
    assert not w.markers and not tags_of(all_effects(w)) & {"covenant"}
    h = rt.hud()
    assert h["resource"] == "Fragments" and h["value"] == 0 and h["window"] == 0


# ==========================================================================
# Kharos
# ==========================================================================
def raise_ward(w):
    w.build.slots[C.ENHANCED_SLOT].cooldown_left = 0
    press(w, C.ENHANCED_SLOT)
    step(w, 0.35)                                     # ward up, action finished
    assert w.player.wards and w.player.action is None


def test_kharos_resolve_needs_block_then_melee_hit():
    w, rt = make_world(Covenant.KHAROS, 0)
    e = dummy(w, SCISSORS)
    # melee hit without stored resolve: no release
    press(w, 0, (e.x, e.y))
    step(w, 0.7, (e.x, e.y))
    assert not any("resolve" in t for t in [tags_of(all_effects(w))])
    hp_plain = e.hp
    assert rt.resolve == 0
    raise_ward(w)
    for _ in range(4):                                # one ward: capped credit
        w.hit_player(10, (ROCK,), source=e)
    assert rt.resolve == RESOLVE_PER_WARD <= RESOLVE_MAX
    released = []
    w.on("hit", lambda w_, ev: released.append(ev) if "resolve" in tags_of([ev["effect"]]) else None)
    w.build.slots[0].cooldown_left = 0
    press(w, 0, (e.x, e.y))
    step(w, 0.7, (e.x, e.y))
    assert rt.resolve == 0 and released
    assert hp_plain - e.hp > 400 - hp_plain             # release added damage beyond the strike


def test_kharos_resolve_is_capped_across_wards():
    w, rt = make_world(Covenant.KHAROS, 0)
    e = dummy(w, SCISSORS, dx=80)
    for _ in range(4):
        raise_ward(w)
        w.hit_player(10, (ROCK,), source=e)
        w.hit_player(10, (ROCK,), source=e)
        step(w, 0.5)
    assert rt.resolve == RESOLVE_MAX


def test_kharos_counter_window_only_from_rank_1():
    phases = {}
    for rank in (0, 1):
        w, rt = make_world(Covenant.KHAROS, rank)
        e = dummy(w, SCISSORS)
        raise_ward(w)
        w.hit_player(10, (ROCK,), source=e)
        press(w, 0, (e.x, e.y))
        a = w.player.action
        phases[rank] = (a.phase, "counter" in a.tags, bool(w.player.wards))
    assert phases[0] == ("windup", False, True)
    assert phases[1] == ("active", True, False)       # no windup, ward dropped


def test_kharos_counter_window_expires():
    w, rt = make_world(Covenant.KHAROS, 1)
    e = dummy(w, SCISSORS)
    raise_ward(w)
    w.hit_player(10, (ROCK,), source=e)
    assert rt.hud()["label"] == "COUNTER"
    step(w, 0.7)
    press(w, 0, (e.x, e.y))
    assert w.player.action.phase == "windup"


def test_kharos_rank2_fortified_release_transforms_enhanced_slot():
    items = [Item.base(Form.DEFENSE, ROCK), Item.base(Form.MELEE, PAPER),
             Item.base(Form.MELEE, ROCK)]
    shapes = {}
    for rank in (1, 2):
        w, rt = make_world(Covenant.KHAROS, rank, items)
        e = dummy(w, SCISSORS, dx=40)
        press(w, 0)                                   # slot 0 ward
        step(w, 0.35)
        w.hit_player(10, (ROCK,), source=e)
        assert rt.resolve == 1
        rt.counter_window = 0                         # isolate the rank-2 effect
        press(w, C.ENHANCED_SLOT, (e.x, e.y))
        a = w.player.action
        shapes[rank] = (a.stage["shape"], "fortified" in a.tags, rt.resolve)
    assert shapes[1] == ("arc", False, 1)
    assert shapes[2] == ("ring", True, 0)


def test_kharos_rank2_fortified_ward_strikes_back_on_blocks():
    counts = {}
    for rank in (1, 2):
        w, rt = make_world(Covenant.KHAROS, rank)
        e = dummy(w, SCISSORS, dx=25)
        # store resolve with a slot-0 melee? Kharos kit: [Rock Fists, Paper Cut, Stone Shield]
        raise_ward(w)
        w.hit_player(10, (ROCK,), source=e)
        rt.counter_window = 0
        step(w, 0.2)
        w.build.slots[C.ENHANCED_SLOT].cooldown_left = 0
        press(w, C.ENHANCED_SLOT)
        step(w, 0.2)
        hits = []
        w.on("hit", lambda w_, ev: hits.append(ev) if "fortified" in tags_of([ev["effect"]]) else None)
        for _ in range(3):
            w.hit_player(5, (ROCK,), source=e)
            step(w, 0.4)
        counts[rank] = len(hits)
    assert counts[1] == 0
    assert 1 <= counts[2] <= 3                        # bounded by cooldown / ward life


# ==========================================================================
# Veyra
# ==========================================================================
def test_veyra_spells_leave_capped_anchors():
    w, rt = make_world(Covenant.VEYRA, 0)
    for ang in (-0.4, 0.0, 0.4):
        w.build.slots[1].cooldown_left = 0
        aim = (w.player.x + 100, w.player.y + 100 * ang)
        press(w, 1, aim)
        step(w, 1.2, aim)
    assert len(rt.anchors) == ANCHOR_MAX
    assert all(a["slot"] == 1 for a in rt.anchors)
    rt.reset_transient()
    assert rt.anchors == [] and rt.hud()["value"] == 0


def test_veyra_different_ability_detonates_anchor():
    w, rt = make_world(Covenant.VEYRA, 0)
    e = dummy(w, PAPER, dx=100)
    press(w, 1, (e.x, e.y))                           # crescent hits dummy -> anchor there
    step(w, 0.6, (e.x, e.y))
    assert len(rt.anchors) == 1 and rt.anchors[0]["slot"] == 1
    bursts = []
    w.on("hit", lambda w_, ev: bursts.append(ev) if "weave" in tags_of([ev["effect"]]) else None)
    press(w, 0, (e.x, e.y))                           # Paper Spell glyph on the anchor
    step(w, 1.0, (e.x, e.y))
    assert bursts, "anchor should detonate"
    assert all(a["slot"] == 0 for a in rt.anchors)    # old anchor consumed, new one from slot 0


def test_veyra_same_slot_does_not_detonate():
    w, rt = make_world(Covenant.VEYRA, 0)
    e = dummy(w, PAPER, dx=100)
    press(w, 1, (e.x, e.y))
    step(w, 0.6, (e.x, e.y))
    w.build.slots[1].cooldown_left = 0
    press(w, 1, (e.x, e.y))
    step(w, 0.6, (e.x, e.y))
    assert "weave" not in tags_of(all_effects(w))
    assert len(rt.anchors) == 2


def test_veyra_link_only_from_rank_1_and_bounded():
    results = {}
    for rank in (0, 1):
        w, rt = make_world(Covenant.VEYRA, rank)
        rt.place_anchor(260, 150, (PAPER,), 1)
        rt.place_anchor(260, 230, (SCISSORS,), 1)
        press(w, 0, (400, 190))
        step(w, 0.3, (400, 190))
        leys = [f for f in w.fields if "ley" in f.tags]
        results[rank] = len(leys)
        if rank == 1:
            assert leys[0].elements == (PAPER, SCISSORS)
            w.build.slots[0].cooldown_left = 0
            w.build.slots[1].cooldown_left = 0
            press(w, 1, (400, 190))                   # second cast: still one line
            step(w, 0.3, (400, 190))
            assert len([f for f in w.fields if "ley" in f.tags]) == 1
            step(w, 3.0, (400, 190))
            assert not [f for f in w.fields if "ley" in f.tags]
    assert results == {0: 0, 1: 1}


def test_veyra_ley_line_damages_crossing_foe_with_interval():
    w, rt = make_world(Covenant.VEYRA, 1)
    e = dummy(w, ROCK, dx=60)                         # Paper component crits Rock
    rt.place_anchor(e.x, e.y - 40, (PAPER,), 1)
    rt.place_anchor(e.x, e.y + 40, (PAPER,), 1)
    w.build.slots[0].cooldown_left = 0
    press(w, 0, (400, 100))
    step(w, 1.05, (400, 100))
    hits = 400 - e.hp
    assert hits > 0
    assert hits <= 3 * 9 * 2 + 1                      # at most every 0.5 s


def test_veyra_rank2_echo_consumes_anchors():
    outcome = {}
    for rank in (1, 2):
        w, rt = make_world(Covenant.VEYRA, rank)
        rt.place_anchor(300, 120, (PAPER,), 0)
        rt.place_anchor(300, 260, (PAPER,), 0)
        rt.place_anchor(320, 190, (PAPER,), 0)        # third replaces the oldest
        assert len(rt.anchors) == 2
        press(w, C.ENHANCED_SLOT, (450, 190))
        step(w, 0.4, (450, 190))
        echoes = [x for x in all_effects(w) if "echo" in getattr(x, "tags", set())]
        outcome[rank] = (len(echoes), len(rt.anchors), any("ley" in f.tags for f in w.fields))
    assert outcome[1] == (0, 2, True)                 # rank 1 links instead
    assert 1 <= outcome[2][0] <= ECHO_MAX and outcome[2][1] == 0 and not outcome[2][2]


def test_veyra_echo_does_not_create_anchors_or_recurse():
    w, rt = make_world(Covenant.VEYRA, 2)
    rt.place_anchor(300, 150, (PAPER,), 0)
    rt.place_anchor(300, 230, (PAPER,), 0)
    press(w, C.ENHANCED_SLOT, (450, 190))
    step(w, 2.5, (450, 190))
    # only the primary Boulder may leave an anchor (echo bolts are covenant-tagged)
    assert len(rt.anchors) <= 1


# ==========================================================================
# Syth
# ==========================================================================
def dodge(w, e):
    for _ in range(200):                              # setup: be idle with dash ready
        if w.player.action is None and w.player.dash_cd <= 0 and w.player.dash_time <= 0:
            break
        w.update(DT, InputState(aim=(w.player.x + 100, w.player.y)))
    w.update(DT, InputState(move=(0.0, 1.0), dash=True, aim=(w.player.x + 100, w.player.y)))
    assert w.player.dash_time > 0
    assert w.hit_player(20, (ROCK,), source=e) == "dodged"
    step(w, 0.2)


def test_syth_flow_after_dodge_skips_windup_and_starts_follow_up():
    starts = {}
    for did_dodge in (False, True):
        w, rt = make_world(Covenant.SYTH, 0)
        e = dummy(w, PAPER, dx=60)
        if did_dodge:
            dodge(w, e)
            assert rt.flow > 0
        else:
            step(w, 0.37)
        press(w, 0, (e.x, e.y))
        a = w.player.action
        starts[did_dodge] = (a.stage_index, a.phase, "flow" in a.tags,
                             w.build.slots[0].cooldown_left > 0)
    assert starts[False] == (0, "windup", False, True)
    assert starts[True] == (1, "active", True, False)


def test_syth_flow_after_parry_and_expiry():
    w, rt = make_world(Covenant.SYTH, 0)
    e = dummy(w, ROCK, dx=60)
    press(w, 1)                                       # Scissor Parry
    step(w, 0.05)
    assert w.hit_player(10, (PAPER,), source=e) == "parried"
    assert rt.flow > 0
    step(w, 1.1)
    assert rt.flow == 0


def chain_hit_then_dash(rank):
    w, rt = make_world(Covenant.SYTH, rank)
    e = dummy(w, PAPER, dx=20)
    press(w, 0, (e.x, e.y))
    step(w, 0.17, (e.x, e.y))                          # Snip hits, now in recovery
    assert w.player.chain.hits == 1
    w.update(DT, InputState(dash=True, move=(0.0, 1.0), aim=(e.x, e.y)))
    return w, rt


def test_syth_flow_step_keeps_chain_from_rank_1():
    w0, _ = chain_hit_then_dash(0)
    assert w0.player.chain.count == 0 and w0.player.dash_cd > 0
    w1, rt1 = chain_hit_then_dash(1)
    assert w1.player.dash_time > 0
    assert w1.player.chain.count == 1 and w1.player.dash_cd == 0
    # once per chain step: a second dash right away is a normal (chain-ending) dash
    step(w1, 0.15)
    w1.update(DT, InputState(dash=True, move=(0.0, -1.0), aim=(300, 190)))
    assert w1.player.dash_cd > 0 and w1.player.chain.count == 0


def run_chain_then_enhanced(rank, hits_before):
    w, rt = make_world(Covenant.SYTH, rank)
    e = dummy(w, PAPER, dx=20)
    for i in range(hits_before):
        press(w, 0, (e.x, e.y))
        step(w, 0.2, (e.x, e.y))
    assert w.player.chain.hits == hits_before
    press(w, C.ENHANCED_SLOT, (e.x, e.y))
    step(w, 0.3, (e.x, e.y))
    return w, rt, e


def test_syth_finisher_after_two_chained_hits_only_at_rank_2():
    started = {}
    for rank, hits in ((1, 2), (2, 1), (2, 2)):
        w, rt = make_world(Covenant.SYTH, rank)
        seen = []
        w.on("action_start", lambda w_, ev: seen.append(ev["action"]))
        e = dummy(w, PAPER, dx=20)
        for _ in range(hits):
            press(w, 0, (e.x, e.y))
            step(w, 0.2, (e.x, e.y))
        assert w.player.chain.hits == hits
        press(w, C.ENHANCED_SLOT, (e.x, e.y))
        step(w, 0.25, (e.x, e.y))
        last = seen[-1]
        started[(rank, hits)] = (last.slot, "flow_finisher" in last.tags, last.stage["shape"],
                                 e.opening > 0)
    assert started[(1, 2)][1] is False and started[(1, 2)][2] == "arc"
    assert started[(2, 1)][1] is False
    assert started[(2, 2)][:3] == (C.ENHANCED_SLOT, True, "ring")
    assert started[(2, 2)][3]                         # exposes foes it hits


def test_syth_finisher_once_per_chain():
    w, rt = make_world(Covenant.SYTH, 2)
    e = dummy(w, PAPER, dx=20)
    for _ in range(2):
        press(w, 0, (e.x, e.y))
        step(w, 0.2, (e.x, e.y))
    press(w, C.ENHANCED_SLOT, (e.x, e.y))
    step(w, 0.25, (e.x, e.y))
    assert rt.finisher_used
    rt.reset_transient()
    assert not rt.finisher_used and rt.flow == 0 and not rt.step_ready


# ==========================================================================
# Cross-cutting: ranks differ, ranks never advance from actions, resources reset
# ==========================================================================
def scripted_signature(cov, rank):
    """Same input script at every rank; returns tags + structural outcomes."""
    w, rt = make_world(cov, rank)
    seen = collect_tags(w)
    flow_steps = []
    w.on("dash", lambda w_, ev: flow_steps.append(1) if ev["flow"] else None)
    e = dummy(w, PAPER if cov is not Covenant.KHAROS else SCISSORS, dx=22)
    if cov is Covenant.VEYRA:
        e.x += 60
    for k in range(3):
        if cov is Covenant.KHAROS:
            raise_ward(w)
            w.hit_player(10, (ROCK,), source=e)
            press(w, 0, (e.x, e.y))
            step(w, 0.6, (e.x, e.y))
            w.build.slots[C.ENHANCED_SLOT].cooldown_left = 0
            w.hit_player(10, (ROCK,), source=e) if w.player.wards else None
            press(w, C.ENHANCED_SLOT, (e.x, e.y))
            step(w, 0.6, (e.x, e.y))
        elif cov is Covenant.VEYRA:
            for s in (1, 1, 0, 2):
                w.build.slots[s].cooldown_left = 0
                press(w, s, (e.x, e.y + (k - 1) * 30))
                step(w, 0.7, (e.x, e.y))
        else:
            dodge(w, e)
            w.player.x, w.player.y = e.x - 20, e.y      # back in reach after the dodge
            press(w, 0, (e.x, e.y))
            wait_recovery(w, (e.x, e.y))
            press(w, 0, (e.x, e.y))                   # buffered into the next stage
            wait_recovery(w, (e.x, e.y))
            w.update(DT, InputState(dash=True, move=(0.0, 0.0), aim=(e.x, e.y)))
            step(w, 0.1, (e.x, e.y))
            press(w, C.ENHANCED_SLOT, (e.x, e.y))
            step(w, 0.6, (e.x, e.y))
        w.build.slots[C.ENHANCED_SLOT].cooldown_left = 0
    sig = set(seen) | {f"field:{t}" for f in w.fields for t in f.tags}
    sig |= {"flow_step"} if flow_steps else set()
    return sig, w


@pytest.mark.parametrize("cov", [Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH])
def test_each_rank_adds_a_new_interaction(cov):
    sigs = [scripted_signature(cov, r)[0] for r in (0, 1, 2)]
    assert sigs[0] != sigs[1] != sigs[2] and sigs[0] != sigs[2]
    expected = {Covenant.KHAROS: ("resolve", "counter", "fortified"),
                Covenant.VEYRA: ("weave", "ley", "echo"),
                Covenant.SYTH: ("flow", "flow_step", "flow_finisher")}[cov]
    new1, new2 = expected[1], expected[2]
    assert not any(new1 in s for s in sigs[0])
    assert any(new1 in s for s in sigs[1])
    assert not any(new2 in s for s in sigs[1])
    assert any(new2 in s for s in sigs[2])


@pytest.mark.parametrize("cov", [Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH,
                                 Covenant.UNBLESSED])
@pytest.mark.parametrize("rank", [0, 1])
def test_favoured_actions_never_change_rank(cov, rank):
    if cov is Covenant.UNBLESSED and rank:
        return
    sig, w = scripted_signature(cov, rank) if cov is not Covenant.UNBLESSED else (None, None)
    if w is None:
        w, rt = make_world(cov, 0)
        e = dummy(w, SCISSORS)
        for _ in range(10):
            for s in range(3):
                w.build.slots[s].cooldown_left = 0
                press(w, s, (e.x, e.y))
                step(w, 0.5, (e.x, e.y))
            w.hit_player(5, (ROCK,), source=e)
    assert w.build.rank == rank
    assert w.build.milestones == []


@pytest.mark.parametrize("cov", [Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH])
def test_resources_bounded_and_reset(cov):
    sig, w = scripted_signature(cov, 2)
    rt = w.runtime
    h = rt.hud()
    assert 0 <= h["value"] <= max(h["max"], 0) and h["rank"] == 2
    rt.reset_transient()
    h = rt.hud()
    assert h["window"] == 0
    if cov is Covenant.SYTH:      # value/label mirror the world's live chain; runtime state resets
        assert rt.flow == 0 and not rt.step_ready and not rt.finisher_used
    else:
        assert h["value"] == 0 and h["label"] == ""
