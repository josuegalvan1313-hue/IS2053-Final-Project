"""Unit tests for pure rules: damage matrix, mixed elements, shields, slots,
loadout / blessing validation, favor, essence and rewards."""
import itertools
import random

import pytest

from prototype import config as C
from prototype import rules as R
from prototype.rules import (ALLEGIANCES, CATALOG_ORDER, DEFAULT_LOADOUTS, Ability, Allegiance,
                             Build, Element, Form, Outcome, Reward)

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS


# --------------------------------------------------------------- matrix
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
    res = R.resolve_damage(20, (att,), tgt)
    assert res.total == 20 * mult
    assert res.components[0].outcome is outcome
    assert res.immune == (mult == 0)
    assert res.critical == (mult == 2)


def test_each_affinity_immune_to_exactly_one_element():
    for tgt in R.ELEMENTS:
        assert sum(R.multiplier(a, tgt) == 0 for a in R.ELEMENTS) == 1


def test_player_body_is_neutral():
    for e in R.ELEMENTS:
        assert R.resolve_damage(13, (e,), None).total == 13


def test_mixed_elements_split_evenly_then_summed():
    # Rock+Paper, 20 raw -> 10 Rock + 10 Paper
    assert R.resolve_damage(20, (ROCK, PAPER), ROCK).total == 10 * 1 + 10 * 2
    vs_paper = R.resolve_damage(20, (ROCK, PAPER), PAPER)
    assert vs_paper.total == 10 and vs_paper.partially_immune and not vs_paper.immune
    assert R.resolve_damage(20, (ROCK, PAPER), SCISSORS).total == 20
    # no rounding before display
    assert R.resolve_damage(7, (ROCK, SCISSORS), PAPER).total == pytest.approx(7.0)


def test_mixed_element_damage_is_never_fully_immune():
    for a, b in itertools.permutations(R.ELEMENTS, 2):
        for tgt in R.ELEMENTS:
            assert not R.resolve_damage(10, (a, b), tgt).immune


def test_duplicate_or_empty_elements_rejected():
    with pytest.raises(ValueError):
        R.resolve_damage(10, (ROCK, ROCK), PAPER)
    with pytest.raises(ValueError):
        R.resolve_damage(10, (), PAPER)


# --------------------------------------------------------------- shields
def test_shield_immune_component_costs_no_durability():
    res = R.resolve_shield(30, (SCISSORS,), ROCK, 35)
    assert res.durability == 35 and res.immune_blocked == 30 and res.overflow == 0
    assert res.meaningful and not res.broken


def test_shield_normal_and_critical_consumption():
    assert R.resolve_shield(10, (ROCK,), ROCK, 35).durability == 25
    assert R.resolve_shield(10, (PAPER,), ROCK, 35).durability == 15   # crit eats 2x


def test_shield_overflow_policy():
    # Paper 40 vs Rock shield 35: effective 80, 35 absorbed, 45/80 of raw passes.
    res = R.resolve_shield(40, (PAPER,), ROCK, 35)
    assert res.broken and res.durability == 0
    assert res.absorbed == 35
    assert res.overflow == pytest.approx(40 * 45 / 80)


def test_shield_mixed_elements():
    res = R.resolve_shield(20, (ROCK, SCISSORS), ROCK, 100)
    assert res.durability == 90 and res.immune_blocked == 10 and res.overflow == 0


# --------------------------------------------------------------- slots
def test_enhanced_slot_is_stronger_and_slower():
    ab = Ability.of(Form.MELEE, ROCK)
    normal, enhanced = R.Slot(0, ab), R.Slot(C.ENHANCED_SLOT, ab)
    assert enhanced.base_power() == pytest.approx(normal.base_power() * C.ENHANCED_POWER)
    assert enhanced.cooldown() == pytest.approx(normal.cooldown() * C.ENHANCED_COOLDOWN)
    shield = R.Slot(C.ENHANCED_SLOT, Ability.of(Form.DEFENSE, ROCK))
    assert shield.base_power() == pytest.approx(C.DEFENSE["power"] * 1.3)


def test_cooldowns_are_independent():
    b = Build.new(Allegiance.UNBLESSED, DEFAULT_LOADOUTS[Allegiance.UNBLESSED])
    assert b.slots[0].trigger()
    assert not b.slots[0].trigger()            # still cooling
    assert b.slots[1].ready and b.slots[2].ready
    b.slots[0].tick(b.slots[0].cooldown())
    assert b.slots[0].ready


def test_ability_catalog_has_nine_named_abilities():
    assert len(R.CATALOG) == 9 and len(set(R.CATALOG.values())) == 9
    assert len(CATALOG_ORDER) == 9


# --------------------------------------------------------------- loadouts
ALL_ABILITIES = [Ability.of(f, e) for f, e in CATALOG_ORDER]


def test_default_loadouts_are_valid():
    for a in ALLEGIANCES:
        assert R.validate_loadout(DEFAULT_LOADOUTS[a], a) == []


def test_blessing_restrictions():
    melee = [Ability.of(Form.MELEE, ROCK), Ability.of(Form.MELEE, PAPER),
             Ability.of(Form.MELEE, SCISSORS)]
    assert R.validate_loadout(melee, Allegiance.SCISSORS) == []
    assert any("Defense" in e for e in R.validate_loadout(melee, Allegiance.ROCK))
    assert any("Ranged" in e for e in R.validate_loadout(melee, Allegiance.PAPER))
    with_ranged = melee[:2] + [Ability.of(Form.RANGED, ROCK)]
    assert any("Ranged" in e for e in R.validate_loadout(with_ranged, Allegiance.SCISSORS))
    assert R.validate_loadout(with_ranged, Allegiance.PAPER) == []


def test_single_offensive_element_rejected():
    abil = [Ability.of(Form.MELEE, ROCK), Ability.of(Form.RANGED, ROCK),
            Ability.of(Form.DEFENSE, PAPER)]
    assert R.validate_loadout(abil, Allegiance.UNBLESSED)
    defense_only = [Ability.of(Form.DEFENSE, e) for e in R.ELEMENTS]
    assert R.validate_loadout(defense_only, Allegiance.ROCK)


def test_every_valid_loadout_can_damage_every_affinity():
    """Exhaustive: elemental immunity can never make an encounter impossible."""
    valid = 0
    for combo in itertools.product(ALL_ABILITIES, repeat=3):
        for a in ALLEGIANCES:
            if not R.validate_loadout(list(combo), a):
                valid += 1
                for aff in R.ELEMENTS:
                    assert R.can_damage(list(combo), aff)
    assert valid > 100


# --------------------------------------------------------------- favor / essence
def test_favor_only_from_patron_sources_and_evolves_once():
    b = Build.new(Allegiance.ROCK, DEFAULT_LOADOUTS[Allegiance.ROCK])
    assert not b.gain_favor("crit") and b.favor == 0
    evolved_at = None
    for k in range(50):
        if b.gain_favor("block"):
            evolved_at = k
            break
    assert evolved_at is not None and b.evolved
    assert not b.gain_favor("block")           # no second evolution
    assert b.mods.shield == pytest.approx(1.6)


def test_blessing_evolution_effects():
    for alleg, attr in ((Allegiance.PAPER, "ranged"), (Allegiance.SCISSORS, "move")):
        before = getattr(R.blessing_mods(alleg, False), attr)
        after = getattr(R.blessing_mods(alleg, True), attr)
        assert after > before
    assert R.blessing_mods(Allegiance.SCISSORS, True).dash_cooldown < 1
    assert R.blessing_mods(Allegiance.PAPER, True).fusion_strength > C.FUSION_STRENGTH


def test_unblessed_gets_essence_not_favor():
    b = Build.new(Allegiance.UNBLESSED, DEFAULT_LOADOUTS[Allegiance.UNBLESSED])
    assert not b.gain_favor("room_clear") and b.favor == 0
    assert not b.gain_essence(C.ESSENCE_THRESHOLD - 1)
    assert b.gain_essence(1) and b.forbidden_pending
    blessed = Build.new(Allegiance.PAPER, DEFAULT_LOADOUTS[Allegiance.PAPER])
    assert not blessed.gain_essence(1000) and not blessed.forbidden_pending


def test_forbidden_options_and_dual_affinity():
    b = Build.new(Allegiance.UNBLESSED, DEFAULT_LOADOUTS[Allegiance.UNBLESSED])
    b.forbidden_pending = True
    opts = R.generate_forbidden(b, random.Random(1))
    assert {o.kind for o in opts} == {"dual", "siphon", "abyssal"}
    dual = next(o for o in opts if o.kind == "dual")
    ok, _, _ = R.apply_reward(b, dual)
    assert ok and len(b.slots[dual.slot].ability.elements) == 2
    assert b.forbidden_taken and not b.forbidden_pending
    assert R.reward_problem(b, Reward("siphon")) is not None    # only one forbidden power


def test_dual_affinity_refused_on_shields():
    b = Build.new(Allegiance.ROCK, DEFAULT_LOADOUTS[Allegiance.ROCK])
    assert R.reward_problem(b, Reward("dual", 2, PAPER)) is not None


# --------------------------------------------------------------- rewards
def test_reward_generation_always_three_valid_cards():
    for a in ALLEGIANCES:
        for seed in range(30):
            rng = random.Random(seed)
            b = Build.new(a, DEFAULT_LOADOUTS[a])
            for _ in range(4):
                cards = R.generate_rewards(b, rng, 3)
                assert len(cards) == 3
                for c in cards:
                    assert R.reward_problem(b, c) is None
                ok, _, _ = R.apply_reward(b, rng.choice(cards))
                assert ok
                assert R.validate_loadout(b.abilities, a) == []


def test_first_reward_screen_offers_fusion():
    b = Build.new(Allegiance.ROCK, DEFAULT_LOADOUTS[Allegiance.ROCK])
    for seed in range(20):
        cards = R.generate_rewards(b, random.Random(seed), 3, require_fusion=True)
        assert any(c.kind == "fuse" for c in cards)


def test_reward_fallback_prevents_softlock(monkeypatch):
    b = Build.new(Allegiance.ROCK, DEFAULT_LOADOUTS[Allegiance.ROCK])
    monkeypatch.setattr(R, "reward_pool", lambda build: [])
    cards = R.generate_rewards(b, random.Random(0), 3)
    assert [c.kind for c in cards] == ["recover"] * 3


def test_invalid_reward_rejected_without_mutation():
    b = Build.new(Allegiance.SCISSORS, DEFAULT_LOADOUTS[Allegiance.SCISSORS])
    before = list(b.abilities)
    # Attuning the only Rock melee to Scissors leaves two offensive elements; fine.
    # Attuning so only one element remains must be refused:
    b.slots[1].ability = Ability.of(Form.MELEE, SCISSORS)
    before = list(b.abilities)
    ok, _, why = R.apply_reward(b, Reward("attune", 2, SCISSORS))
    assert not ok and "two different" in why
    assert b.abilities == before
    ok, _, _ = R.apply_reward(b, Reward("fuse", 2))          # slot 3 cannot fuse into itself
    assert not ok


def test_fuse_reward_links_donor_once():
    b = Build.new(Allegiance.PAPER, DEFAULT_LOADOUTS[Allegiance.PAPER])
    assert R.apply_reward(b, Reward("fuse", 0))[0]
    assert b.slots[2].fusion_donors == {0}
    assert not R.apply_reward(b, Reward("fuse", 0))[0]
