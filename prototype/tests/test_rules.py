"""Pure rules: matrix, rejection/openings, layered shields, items, loadout
viability, covenant restrictions, milestone-only ranks and rewards."""
import itertools
import random

import pytest

from prototype import config as C
from prototype import rules as R
from prototype.rules import (COVENANTS, Build, Covenant, Element, Form, Item, Outcome, Reward,
                             default_loadout)

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS


# ------------------------------------------------------------------ matrix (kept from 0.1)
@pytest.mark.parametrize("att,tgt,mult,outcome", [
    (ROCK, ROCK, 1, Outcome.NORMAL), (ROCK, PAPER, 0, Outcome.IMMUNE),
    (ROCK, SCISSORS, 2, Outcome.CRITICAL),
    (PAPER, ROCK, 2, Outcome.CRITICAL), (PAPER, PAPER, 1, Outcome.NORMAL),
    (PAPER, SCISSORS, 0, Outcome.IMMUNE),
    (SCISSORS, ROCK, 0, Outcome.IMMUNE), (SCISSORS, PAPER, 2, Outcome.CRITICAL),
    (SCISSORS, SCISSORS, 1, Outcome.NORMAL),
])
def test_all_nine_outcomes(att, tgt, mult, outcome):
    assert R.multiplier(att, tgt) == mult
    res = R.resolve_hit(20, (att,), tgt)
    assert res.total == 20 * mult
    assert res.components[0].outcome is outcome
    assert res.rejected == (mult == 0)


def test_counter_and_rejected_elements():
    for aff in R.ELEMENTS:
        assert R.multiplier(R.counter_element(aff), aff) == 2
        assert R.multiplier(R.rejected_element(aff), aff) == 0


def test_immunity_is_absolute_outside_openings():
    """No general damage floor: wrong element stays zero."""
    res = R.resolve_hit(1000, (ROCK,), PAPER)
    assert res.total == 0 and res.rejected and res.label == "REJECTED"


def test_opening_breakthrough_is_partial_and_only_for_immune_components():
    res = R.resolve_hit(20, (ROCK,), PAPER, opening=True)
    assert res.total == 20 * C.OPENING_RATIO and res.breakthrough and not res.rejected
    assert res.label == "OPENING"
    normal = R.resolve_hit(20, (ROCK,), ROCK, opening=True)
    crit = R.resolve_hit(20, (ROCK,), SCISSORS, opening=True)
    assert normal.total == 20 and crit.total == 40          # unchanged by the opening


def test_mixed_elements_split_then_sum():
    assert R.resolve_hit(20, (ROCK, PAPER), ROCK).total == 10 + 20
    mixed = R.resolve_hit(20, (ROCK, PAPER), PAPER)
    assert mixed.total == 10 and mixed.partially_rejected and not mixed.rejected
    assert R.resolve_hit(20, (ROCK, PAPER), SCISSORS).total == 20


def test_dual_element_is_versatile_not_double():
    """A dual item deals the average of its two elements: never double damage,
    never fully rejected."""
    for a, b in itertools.permutations(R.ELEMENTS, 2):
        for tgt in R.ELEMENTS:
            dual = R.resolve_hit(20, (a, b), tgt)
            singles = (R.resolve_hit(20, (a,), tgt).total + R.resolve_hit(20, (b,), tgt).total) / 2
            assert dual.total == pytest.approx(singles)
            assert not dual.rejected


def test_duplicate_or_empty_elements_rejected():
    with pytest.raises(ValueError):
        R.resolve_hit(10, (ROCK, ROCK), PAPER)
    with pytest.raises(ValueError):
        R.resolve_hit(10, (), PAPER)


# ------------------------------------------------------------------ shields (R-01 / R-02)
def test_single_layer_matrix():
    assert R.resolve_shield(30, (SCISSORS,), ROCK, 35).durability == 35   # immune
    assert R.resolve_shield(10, (ROCK,), ROCK, 35).durability == 25
    assert R.resolve_shield(10, (PAPER,), ROCK, 35).durability == 15      # x2 loss


def test_simultaneous_allocation_is_order_independent():
    """Review R-02: 20 raw Paper+Rock vs Rock shield 15 -> same overflow either order."""
    a = R.resolve_shield(20, (PAPER, ROCK), ROCK, 15)
    b = R.resolve_shield(20, (ROCK, PAPER), ROCK, 15)
    assert a.overflow == pytest.approx(b.overflow) == pytest.approx(10.0)
    assert a.durability == b.durability == 0


def test_layer_stops_immune_component_even_when_breaking():
    res = R.resolve_shield(40, (PAPER, SCISSORS), ROCK, 10)
    # Scissors half (20) is stopped by immunity; Paper half (20 raw, 40 eff) breaks the layer.
    assert res.layers[0].immune_blocked == 20 and res.layers[0].broken
    assert res.overflow == pytest.approx(20 * (40 - 10) / 40)


@pytest.mark.parametrize("incoming", [ROCK, PAPER, SCISSORS])
def test_two_layers_keep_their_own_affinities(incoming):
    """Review R-01: a donor layer keeps its element. Outer Rock 20, inner Paper 20."""
    res = R.resolve_shield_layers(30, (incoming,), [(ROCK, 20), (PAPER, 20)])
    outer, inner = res.layers
    if incoming is SCISSORS:      # Rock layer immune to Scissors: inner untouched
        assert outer.immune_blocked == 30 and inner.absorbed == 0 and res.overflow == 0
    elif incoming is ROCK:        # outer takes 20, remaining 10 raw Rock is stopped by Paper
        assert outer.broken and inner.immune_blocked == pytest.approx(10) and res.overflow == 0
    else:                         # Paper crits Rock: 60 eff, outer absorbs 20 -> 20 raw left
        assert outer.broken and inner.absorbed == pytest.approx(20) and res.overflow == 0


def test_layer_order_matters_and_is_explicit():
    rock_out = R.resolve_shield_layers(30, (PAPER,), [(ROCK, 20), (SCISSORS, 50)])
    sc_out = R.resolve_shield_layers(30, (PAPER,), [(SCISSORS, 50), (ROCK, 20)])
    assert rock_out.layers[1].immune_blocked > 0        # Scissors inner rejects the remainder
    assert sc_out.layers[0].immune_blocked == 30        # Scissors outer rejects all of it


# ------------------------------------------------------------------ items / slots
def test_enhanced_slot_is_stronger_and_slower():
    it = Item.base(Form.MELEE, ROCK)
    normal, enhanced = R.Slot(0, it), R.Slot(C.ENHANCED_SLOT, it)
    assert enhanced.base_power() == pytest.approx(normal.base_power() * C.ENHANCED_POWER)
    assert enhanced.cooldown() == pytest.approx(normal.cooldown() * C.ENHANCED_COOLDOWN)


def test_reject_penalty_is_bounded():
    for f, e in itertools.product(R.FORMS, R.ELEMENTS):
        pen = R.reject_penalty(R.Slot(0, Item.base(f, e)))
        assert C.REJECT_PENALTY_MIN <= pen <= C.REJECT_PENALTY_MAX


def test_movesets_have_distinct_timing_and_shapes():
    shapes = {Item.base(f, e).stage(0)["shape"] for f in R.FORMS for e in R.ELEMENTS}
    assert {"arc", "bolt", "glyph", "ward"} <= shapes
    rock = Item.base(Form.MELEE, ROCK).stage(0)
    sc = Item.base(Form.MELEE, SCISSORS).stage(0)
    assert rock["windup"] > sc["windup"] and rock["impact"] > sc["impact"]
    assert Item.base(Form.MELEE, SCISSORS).stages == 3


def test_modifiers_change_behaviour():
    base = Item.base(Form.MELEE, ROCK).stage(0)
    swift = Item.base(Form.MELEE, ROCK, "swift").stage(0)
    heavy = Item.base(Form.MELEE, ROCK, "heavy").stage(0)
    long_ = Item.base(Form.MELEE, ROCK, "reach").stage(0)
    assert swift["windup"] < base["windup"] and swift["recovery"] < base["recovery"]
    assert heavy["impact"] > base["impact"] and heavy["windup"] > base["windup"]
    assert long_["reach"] > base["reach"]


# ------------------------------------------------------------------ loadouts / covenants
def test_default_loadouts_valid():
    for cov in COVENANTS:
        assert R.validate_loadout(default_loadout(cov), cov) == []


def test_covenant_restrictions():
    ranged = Item.base(Form.RANGED, ROCK)
    assert R.item_allowed(ranged, Covenant.KHAROS)
    assert R.item_allowed(ranged, Covenant.SYTH)
    assert R.item_allowed(Item.base(Form.MELEE, ROCK), Covenant.VEYRA)
    assert R.item_allowed(ranged, Covenant.UNBLESSED) is None
    no_def = [Item.base(Form.MELEE, ROCK), Item.base(Form.MELEE, PAPER),
              Item.base(Form.MELEE, SCISSORS)]
    assert any("Defense" in e for e in R.validate_loadout(no_def, Covenant.KHAROS))
    one_ranged = [Item.base(Form.RANGED, ROCK), Item.base(Form.DEFENSE, PAPER),
                  Item.base(Form.DEFENSE, ROCK)]
    assert R.validate_loadout(one_ranged, Covenant.VEYRA)


def test_relics_only_for_the_unblessed():
    relic = Item("relic_champion", (ROCK,), source="relic")
    for cov in (Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH):
        assert "relic" in R.item_allowed(relic, cov).lower()
    assert R.item_allowed(relic, Covenant.UNBLESSED) is None


def test_catalog_respects_covenant_forms():
    for cov in COVENANTS:
        forms = R.COVENANT_INFO[cov]["forms"]
        assert all(i.form in forms for i in R.catalog_for(cov))


def test_every_valid_loadout_can_damage_every_affinity():
    """Exhaustive over each covenant's catalog: immunity can never make a room impossible."""
    total = 0
    for cov in COVENANTS:
        cat = R.catalog_for(cov)
        for combo in itertools.product(cat, repeat=3):
            if not R.validate_loadout(list(combo), cov):
                total += 1
                assert all(R.can_damage(list(combo), a) for a in R.ELEMENTS)
    assert total > 100


def test_dual_item_counts_both_elements_for_viability():
    dual = Item(Item.base(Form.MELEE, ROCK).moveset, (ROCK, PAPER))
    items = [dual, Item.base(Form.DEFENSE, ROCK), Item.base(Form.DEFENSE, PAPER)]
    assert R.validate_loadout(items, Covenant.UNBLESSED) == []
    assert not R.validate_loadout([Item.base(Form.MELEE, ROCK), Item.base(Form.DEFENSE, ROCK),
                                   Item.base(Form.DEFENSE, PAPER)], Covenant.UNBLESSED) == []


def test_dual_wards_refused():
    ward = Item(Item.base(Form.DEFENSE, ROCK).moveset, (ROCK, PAPER))
    assert R.validate_loadout([Item.base(Form.MELEE, ROCK), Item.base(Form.MELEE, PAPER), ward],
                              Covenant.KHAROS)


# ------------------------------------------------------------------ ranks: milestones only
def test_rank_advances_only_through_milestones_once_in_order():
    b = Build.new(Covenant.KHAROS, default_loadout(Covenant.KHAROS))
    assert b.rank == 0
    assert not b.grant_milestone("not_a_milestone")
    assert b.grant_milestone("floor1_boss") and b.rank == 1
    assert not b.grant_milestone("floor1_boss") and b.rank == 1        # once
    assert b.grant_milestone("floor2_room2") and b.rank == 2
    assert b.rank == R.MAX_RANK


def test_build_has_no_favor_or_action_counters():
    b = Build.new(Covenant.SYTH, default_loadout(Covenant.SYTH))
    for removed in ("favor", "gain_favor", "evolved", "essence", "gain_essence"):
        assert not hasattr(b, removed)


def test_unblessed_never_gains_rank():
    b = Build.new(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED))
    for m in R.MILESTONES:
        assert not b.grant_milestone(m)
    assert b.rank == 0 and b.milestones == list(R.MILESTONES)


def test_rank_texts_are_mechanical_not_percentages():
    for cov in (Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH):
        ranks = R.COVENANT_INFO[cov]["ranks"]
        assert len(ranks) == R.MAX_RANK + 1
        for name, desc in ranks:
            assert "%" not in desc


# ------------------------------------------------------------------ fusion / previews / rewards
def test_fusion_preview_covers_all_nine_pairs():
    for pf, df in itertools.product(R.FORMS, R.FORMS):
        text = R.fusion_preview(Item.base(pf, ROCK), Item.base(df, PAPER))
        assert "Paper" in text


def test_damage_preview_matches_resolution():
    it = Item.base(Form.MELEE, ROCK)
    prev = R.damage_preview(it)
    assert prev[PAPER][0] == "REJECTED" and prev[SCISSORS][0] == "CRIT"
    assert prev[ROCK][1] == pytest.approx(it.stage(0)["power"])


def test_rewards_always_three_valid_and_first_offers_fusion():
    for cov in COVENANTS:
        for seed in range(20):
            b = Build.new(cov, default_loadout(cov))
            cards = R.generate_rewards(b, random.Random(seed), 3, require_fusion=True)
            assert len(cards) == 3 and any(c.kind == "fuse" for c in cards)
            assert all(R.reward_problem(b, c) is None for c in cards)


def test_invalid_reward_refused_without_mutation():
    b = Build.new(Covenant.KHAROS, default_loadout(Covenant.KHAROS))
    assert not R.apply_reward(b, Reward("fuse", 2))[0]
    assert R.apply_reward(b, Reward("fuse", 0))[0]
    assert not R.apply_reward(b, Reward("fuse", 0))[0]
    assert b.slots[2].fusion_donors == {0}
