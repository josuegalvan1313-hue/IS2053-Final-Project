"""Merchant, forge, stash and relic transactions (atomic, never invalid)."""
import random

import pytest

from prototype import config as C
from prototype import economy as E
from prototype.rules import (Build, Covenant, Element, Form, Fragment, Item, damage_preview,
                             default_loadout, validate_loadout)

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS


def build(cov=Covenant.UNBLESSED, gold=200):
    b = Build.new(cov, default_loadout(cov))
    b.gold = gold
    return b


def snapshot(b):
    return ([(s.item.moveset, s.item.elements, s.item.modifier) for s in b.slots], b.gold,
            [i.name for i in b.inventory], list(b.fragments))


# ------------------------------------------------------------------ merchant
def test_offers_are_seeded_and_covenant_compatible():
    for cov in Covenant:
        b = build(cov)
        a = E.generate_offers(b, random.Random(4))
        c = E.generate_offers(b, random.Random(4))
        assert [o.item.name for o in a] == [o.item.name for o in c]
        assert 1 <= len(a) <= C.SHOP_OFFERS
        for o in a:
            assert o.item.form in __import__("prototype").rules.COVENANT_INFO[cov]["forms"]
            assert o.price > 0


def test_buy_replaces_slot_moves_old_to_stash_and_charges_gold():
    b = build()
    offer = E.Offer(Item.base(Form.MELEE, SCISSORS, "swift"), 35)
    ok, _ = E.buy(b, offer, 0)
    assert ok and b.gold == 165 and offer.sold
    assert b.slots[0].item.name == "Swift Scissor Blade"
    assert [i.base_name for i in b.inventory] == ["Rock Fists"]
    assert not E.buy(b, offer, 0)[0]                       # cannot buy twice


def test_insufficient_gold_changes_nothing():
    b = build(gold=10)
    before = snapshot(b)
    ok, msg = E.buy(b, E.Offer(Item.base(Form.MELEE, PAPER), 25), 0)
    assert not ok and "gold" in msg.lower() and snapshot(b) == before


def test_purchase_that_breaks_viability_is_refused():
    b = build()
    # Unblessed default: Rock Fists, Arcane Slash (Scissors), Paper Spell (Paper).
    b.slots[1].item = Item.base(Form.DEFENSE, ROCK)
    b.slots[2].item = Item.base(Form.RANGED, PAPER)
    before = snapshot(b)
    ok, msg = E.buy(b, E.Offer(Item.base(Form.DEFENSE, PAPER), 25), 0)   # removes Rock offense
    assert not ok and snapshot(b) == before


def test_covenant_restriction_enforced_at_purchase():
    b = build(Covenant.KHAROS)
    ok, msg = E.buy(b, E.Offer(Item.base(Form.RANGED, ROCK), 25), 1)
    assert not ok and "forbids" in msg


def test_stash_limit_and_equip_from_stash():
    b = build()
    for _ in range(C.INVENTORY_SIZE):
        assert E.buy(b, E.Offer(Item.base(Form.MELEE, PAPER), 25), None)[0]
    assert not E.buy(b, E.Offer(Item.base(Form.MELEE, PAPER), 25), None)[0]
    ok, _ = E.equip_from_stash(b, 0, 0)
    assert ok and b.slots[0].item.base_name == "Paper Cut"
    assert b.inventory[0].base_name == "Rock Fists"


def test_leaving_without_buying_is_always_possible():
    b = build(gold=0)
    before = snapshot(b)
    E.generate_offers(b, random.Random(1))
    assert snapshot(b) == before


# ------------------------------------------------------------------ forge
def test_forge_attune_dual_modify_with_preview_and_cost():
    b = build()
    for op, kind in ((E.ForgeOp("attune", 0, element=SCISSORS), "attune"),
                     (E.ForgeOp("dual", 1, element=ROCK), "dual"),
                     (E.ForgeOp("modify", 2, modifier="heavy"), "modify")):
        preview = E.forged_item(b, op)
        gold = b.gold
        ok, _ = E.apply_forge(b, op)
        assert ok, kind
        assert b.slots[op.slot].item.name == preview.name
        assert b.gold == gold - op.cost()
    assert b.slots[0].item.elements == (SCISSORS,)
    assert b.slots[1].item.elements == (SCISSORS, ROCK)
    assert b.slots[2].item.modifier == "heavy"
    assert validate_loadout(b.items, b.covenant) == []


def test_forge_dual_damage_preview_splits():
    b = build()
    op = E.ForgeOp("dual", 0, element=PAPER)          # Rock Fists + Paper
    after = damage_preview(E.forged_item(b, op))
    power = b.slots[0].item.stage(0)["power"]
    assert after[PAPER][1] == pytest.approx(power / 2)          # rock 0 + paper 1x
    assert after[ROCK][1] == pytest.approx(power / 2 + power)   # rock 1x + paper 2x
    assert after[SCISSORS][1] == pytest.approx(power)           # rock 2x + paper 0


def test_forge_refuses_invalid_and_unaffordable_without_changes():
    b = build(gold=0)
    before = snapshot(b)
    assert not E.apply_forge(b, E.ForgeOp("attune", 0, element=PAPER))[0]
    b.gold = 100
    b.slots[1].item = Item.base(Form.DEFENSE, SCISSORS)
    before = snapshot(b)
    ok, msg = E.apply_forge(b, E.ForgeOp("attune", 2, element=ROCK))   # leaves only Rock offense
    assert not ok and snapshot(b) == before
    assert not E.apply_forge(b, E.ForgeOp("dual", 1, element=ROCK))[0]  # wards stay single


def test_fragment_infusion_is_unblessed_only_and_consumes_the_fragment():
    b = build(gold=0)
    E.add_fragment(b, Fragment("Paper Bulwark Shard", PAPER, "Elite Bulwark"))
    opts = [op for op, prob in E.forge_options(b, 0) if op.kind == "infuse" and prob is None]
    assert opts and opts[0].cost() == 0
    ok, _ = E.apply_forge(b, opts[0])
    assert ok and b.slots[0].item.elements == (ROCK, PAPER) and not b.fragments
    blessed = build(Covenant.KHAROS)
    assert not E.add_fragment(blessed, Fragment("x", PAPER, "y"))
    assert E.forge_problem(blessed, E.ForgeOp("infuse", 0, element=PAPER, fragment=0))


def test_forge_options_report_problems_instead_of_hiding():
    b = build(gold=0)
    opts = E.forge_options(b, 0)
    assert opts and all(prob for op, prob in opts if op.cost() > 0)


# ------------------------------------------------------------------ relics
def test_relic_claim_is_atomic_once_only_and_unblessed_only():
    b = build()
    relic = Item("relic_champion", (SCISSORS,), source="relic")
    ok, _ = E.claim_relic(b, relic, "champion", 0)
    assert ok and b.slots[0].item.moveset == "relic_champion"
    assert b.inventory[0].base_name == "Rock Fists" and b.relics_claimed == ["champion"]
    assert not E.claim_relic(b, relic, "champion", None)[0]
    kh = build(Covenant.KHAROS)
    before = snapshot(kh)
    assert not E.claim_relic(kh, relic, "champion", 0)[0] and snapshot(kh) == before


def test_relic_claim_refused_when_it_would_lose_an_item_or_break_viability():
    b = build()
    b.inventory = [Item.base(Form.MELEE, PAPER), Item.base(Form.MELEE, PAPER)]
    relic = Item("relic_archmage", (ROCK,), source="relic")
    before = snapshot(b)
    assert not E.claim_relic(b, relic, "archmage", 0)[0]          # stash full
    assert not E.claim_relic(b, relic, "archmage", None)[0]
    assert snapshot(b) == before
    b.inventory = []
    ward = Item("relic_colossus", (ROCK,), source="relic")
    b.slots[2].item = Item.base(Form.DEFENSE, PAPER)
    assert E.relic_problem(b, ward, "colossus", 1)                 # would leave 1 offense
