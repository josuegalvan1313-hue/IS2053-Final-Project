"""Merchant, forge, stash and relic claims (pure, no pygame).

All transactions are atomic: they validate first and change nothing on failure.
No transaction can produce an invalid loadout, negative gold or a lost relic.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from . import config as C
from .rules import (ELEMENTS, Build, Covenant, Element, Form, Fragment, Item, item_allowed,
                    validate_loadout)

MODIFIER_CHOICES = (None, "swift", "heavy", "reach")
PRICE_BASE = 25
PRICE_MODIFIER = 10
FORGE_COST = {"attune": 25, "dual": 35, "modify": 20, "infuse": 0}


# ==========================================================================
# Merchant
# ==========================================================================
@dataclass
class Offer:
    item: Item
    price: int
    sold: bool = False


def item_price(item: Item) -> int:
    return PRICE_BASE + (PRICE_MODIFIER if item.modifier else 0) + (10 if item.dual else 0)


def generate_offers(build: Build, rng: random.Random, n: int = C.SHOP_OFFERS) -> list[Offer]:
    """Seeded, covenant-compatible offers that differ from what is equipped."""
    forms = [f for f in (Form.MELEE, Form.RANGED, Form.DEFENSE)
             if item_allowed(Item.base(f, Element.ROCK), build.covenant) is None]
    equipped = {(it.moveset, it.elements, it.modifier) for it in build.items}
    pool = []
    for f in forms:
        for e in ELEMENTS:
            for mod in MODIFIER_CHOICES:
                it = Item.base(f, e, mod)
                if (it.moveset, it.elements, it.modifier) not in equipped:
                    pool.append(it)
    rng.shuffle(pool)
    offers, seen = [], set()
    for it in pool:
        if it.moveset in seen:          # variety: one offer per moveset
            continue
        seen.add(it.moveset)
        it.source = "shop"
        offers.append(Offer(it, item_price(it)))
        if len(offers) >= n:
            break
    return offers


def placement_problems(build: Build, item: Item, slot: int) -> list[str]:
    if slot not in (0, 1, 2):
        return ["No such slot."]
    return build.would_be_valid(slot, item)


def _stash_or_drop(build: Build, old: Item) -> None:
    if len(build.inventory) < C.INVENTORY_SIZE:
        build.inventory.append(old)


def buy(build: Build, offer: Offer, slot: int | None) -> tuple[bool, str]:
    """Buy an offer into `slot` (replacing; the old item goes to the stash if it
    has room) or into the stash when `slot` is None."""
    if offer.sold:
        return False, "Already sold."
    if build.gold < offer.price:
        return False, f"Not enough gold ({build.gold}/{offer.price})."
    why = item_allowed(offer.item, build.covenant)
    if why:
        return False, why
    if slot is None:
        if len(build.inventory) >= C.INVENTORY_SIZE:
            return False, "Stash is full."
        build.inventory.append(offer.item.copy())
    else:
        probs = placement_problems(build, offer.item, slot)
        if probs:
            return False, probs[0]
        old = build.slots[slot].item
        build.slots[slot].item = offer.item.copy()
        build.slots[slot].cooldown_left = 0.0
        _stash_or_drop(build, old)
    build.gold -= offer.price
    offer.sold = True
    return True, "Purchased."


def equip_from_stash(build: Build, index: int, slot: int) -> tuple[bool, str]:
    """Swap a stashed item with an equipped one (free)."""
    if not 0 <= index < len(build.inventory):
        return False, "Nothing there."
    item = build.inventory[index]
    probs = placement_problems(build, item, slot)
    if probs:
        return False, probs[0]
    build.inventory[index] = build.slots[slot].item
    build.slots[slot].item = item
    build.slots[slot].cooldown_left = 0.0
    return True, "Equipped."


# ==========================================================================
# Forge
# ==========================================================================
@dataclass(frozen=True)
class ForgeOp:
    kind: str                      # attune | dual | modify | infuse
    slot: int
    element: Element | None = None
    modifier: str | None = None
    fragment: int | None = None    # index into build.fragments (infuse)

    def cost(self) -> int:
        return FORGE_COST[self.kind]

    def label(self) -> str:
        if self.kind == "attune":
            return f"Attune to {self.element.value}"
        if self.kind == "dual":
            return f"Add {self.element.value} affinity"
        if self.kind == "infuse":
            return f"Infuse {self.element.value} (fragment)"
        return f"Reforge: {'Plain' if self.modifier is None else self.modifier.title()}"


def forged_item(build: Build, op: ForgeOp) -> Item:
    it = build.slots[op.slot].item.copy()
    if op.kind == "attune":
        rest = tuple(e for e in it.elements[1:] if e is not op.element)
        it.elements = (op.element,) + rest
    elif op.kind in ("dual", "infuse"):
        it.elements = it.elements + (op.element,)
    elif op.kind == "modify":
        it.modifier = op.modifier
    return it


def forge_problem(build: Build, op: ForgeOp) -> str | None:
    if op.slot not in (0, 1, 2):
        return "No such slot."
    it = build.slots[op.slot].item
    if op.kind == "attune" and op.element is it.primary:
        return "Already that element."
    if op.kind in ("dual", "infuse"):
        if it.form is Form.DEFENSE:
            return "Wards hold one affinity."
        if it.dual or op.element in it.elements:
            return "Already dual-element."
    if op.kind == "infuse":
        if build.blessed:
            return "Only the Unblessed can absorb dungeon fragments."
        if op.fragment is None or not 0 <= op.fragment < len(build.fragments):
            return "No fragment."
        if build.fragments[op.fragment].element is not op.element:
            return "Fragment element mismatch."
    if op.kind == "modify" and op.modifier == it.modifier:
        return "Already has that behaviour."
    if build.gold < op.cost():
        return f"Not enough gold ({build.gold}/{op.cost()})."
    errs = validate_loadout([forged_item(build, op) if i == op.slot else s.item
                             for i, s in enumerate(build.slots)], build.covenant)
    return errs[0] if errs else None


def forge_options(build: Build, slot: int) -> list[tuple[ForgeOp, str | None]]:
    """All forge operations for a slot with their problem (None = available)."""
    it = build.slots[slot].item
    ops = []
    for e in ELEMENTS:
        if e is not it.primary:
            ops.append(ForgeOp("attune", slot, element=e))
    if it.offensive and not it.dual:
        for e in ELEMENTS:
            if e not in it.elements:
                ops.append(ForgeOp("dual", slot, element=e))
                if not build.blessed:
                    for fi, frag in enumerate(build.fragments):
                        if frag.element is e:
                            ops.append(ForgeOp("infuse", slot, element=e, fragment=fi))
                            break
    for mod in MODIFIER_CHOICES:
        if mod != it.modifier:
            ops.append(ForgeOp("modify", slot, modifier=mod))
    return [(op, forge_problem(build, op)) for op in ops]


def apply_forge(build: Build, op: ForgeOp) -> tuple[bool, str]:
    problem = forge_problem(build, op)
    if problem:
        return False, problem
    build.slots[op.slot].item = forged_item(build, op)
    build.gold -= op.cost()
    if op.kind == "infuse":
        build.fragments.pop(op.fragment)
    return True, "Forged."


# ==========================================================================
# Relics (Unblessed) — claim once, atomically
# ==========================================================================
def relic_problem(build: Build, item: Item, relic_id: str, slot: int | None) -> str | None:
    if build.covenant is not Covenant.UNBLESSED:
        return "Your covenant forbids absorbing dungeon relics."
    if relic_id in build.relics_claimed:
        return "Already claimed."
    if slot is None:
        if len(build.inventory) >= C.INVENTORY_SIZE:
            return "Stash is full."
        return None
    probs = placement_problems(build, item, slot)
    if probs:
        return probs[0]
    if len(build.inventory) >= C.INVENTORY_SIZE:
        return "Stash is full: the replaced item would be lost. Stash or swap first."
    return None


def claim_relic(build: Build, item: Item, relic_id: str, slot: int | None) -> tuple[bool, str]:
    """Claim a relic into a slot (replaced item goes to the stash) or the stash."""
    problem = relic_problem(build, item, relic_id, slot)
    if problem:
        return False, problem
    if slot is None:
        build.inventory.append(item.copy())
    else:
        build.inventory.append(build.slots[slot].item)
        build.slots[slot].item = item.copy()
        build.slots[slot].cooldown_left = 0.0
    build.relics_claimed.append(relic_id)
    return True, "Claimed."


def add_fragment(build: Build, fragment: Fragment) -> bool:
    """Unblessed only; blessed players cannot absorb dungeon power."""
    if build.blessed:
        return False
    build.fragments.append(fragment)
    return True
