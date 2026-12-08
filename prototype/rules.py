"""Pure game rules for Prototype 0.2 — no pygame imports, unit-testable.

Covers: the universal Rock/Paper/Scissors matrix, hit resolution with
rejection and skill-based openings, layered shields, items (equipment),
slots, covenant data and restrictions, loadout viability, milestone-only
covenant ranks, and room rewards.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from . import config as C
from . import moves as M


# ==========================================================================
# Elements and the damage matrix (unchanged from 0.1: 0 / 1 / 2)
# ==========================================================================
class Element(Enum):
    ROCK = "Rock"
    PAPER = "Paper"
    SCISSORS = "Scissors"


ELEMENTS = (Element.ROCK, Element.PAPER, Element.SCISSORS)

MATRIX: dict[Element, dict[Element, float]] = {
    Element.ROCK: {Element.ROCK: 1.0, Element.PAPER: 0.0, Element.SCISSORS: 2.0},
    Element.PAPER: {Element.ROCK: 2.0, Element.PAPER: 1.0, Element.SCISSORS: 0.0},
    Element.SCISSORS: {Element.ROCK: 0.0, Element.PAPER: 2.0, Element.SCISSORS: 1.0},
}


class Outcome(Enum):
    IMMUNE = "immune"            # rejected
    NORMAL = "normal"
    CRITICAL = "critical"
    BREAKTHROUGH = "breakthrough"  # an otherwise immune component during an opening


def multiplier(attacker: Element, target: Element | None) -> float:
    if target is None:
        return 1.0
    return MATRIX[attacker][target]


def counter_element(affinity: Element) -> Element:
    """The element that deals critical damage to `affinity`."""
    return next(e for e in ELEMENTS if MATRIX[e][affinity] > 1)


def rejected_element(affinity: Element) -> Element:
    """The element that `affinity` rejects (deals zero)."""
    return next(e for e in ELEMENTS if MATRIX[e][affinity] == 0)


def split_amount(amount: float, elements: tuple[Element, ...]) -> list[tuple[Element, float]]:
    if not elements:
        raise ValueError("an attack needs at least one element")
    if len(set(elements)) != len(elements):
        raise ValueError("duplicate elements in one attack")
    share = amount / len(elements)
    return [(e, share) for e in elements]


@dataclass(frozen=True)
class Component:
    element: Element
    raw: float
    mult: float
    amount: float
    outcome: Outcome


@dataclass(frozen=True)
class HitResult:
    components: tuple[Component, ...]

    @property
    def total(self) -> float:
        return sum(c.amount for c in self.components)

    @property
    def rejected(self) -> bool:
        """Every component was rejected and nothing broke through."""
        return all(c.outcome is Outcome.IMMUNE for c in self.components)

    @property
    def partially_rejected(self) -> bool:
        return not self.rejected and any(c.outcome is Outcome.IMMUNE for c in self.components)

    @property
    def critical(self) -> bool:
        return any(c.outcome is Outcome.CRITICAL for c in self.components)

    @property
    def breakthrough(self) -> bool:
        return any(c.outcome is Outcome.BREAKTHROUGH for c in self.components)

    @property
    def label(self) -> str:
        if self.rejected:
            return "REJECTED"
        if self.breakthrough:
            return "OPENING"
        if self.critical:
            return "CRIT"
        return "HIT"

    # 0.1 compatibility
    @property
    def immune(self) -> bool:
        return self.rejected


def resolve_hit(amount: float, elements: tuple[Element, ...], target_affinity: Element | None,
                opening: bool = False) -> HitResult:
    """Evaluate each component individually, then sum. During an `opening`, a
    component that would be rejected deals OPENING_RATIO of its raw share
    instead (normal and critical components are unchanged)."""
    comps = []
    for e, raw in split_amount(amount, elements):
        m = multiplier(e, target_affinity)
        if m == 0 and opening:
            comps.append(Component(e, raw, m, raw * C.OPENING_RATIO, Outcome.BREAKTHROUGH))
        elif m == 0:
            comps.append(Component(e, raw, m, 0.0, Outcome.IMMUNE))
        else:
            comps.append(Component(e, raw, m, raw * m,
                                   Outcome.CRITICAL if m > 1 else Outcome.NORMAL))
    return HitResult(tuple(comps))


resolve_damage = resolve_hit  # 0.1 name


# ==========================================================================
# Shields: ordered layers, simultaneous allocation (fixes review R-01/R-02)
# ==========================================================================
@dataclass(frozen=True)
class LayerReport:
    affinity: Element
    absorbed: float          # effective damage removed from this layer
    immune_blocked: float    # raw damage this layer stopped by immunity
    durability: float        # after the hit
    broken: bool


@dataclass(frozen=True)
class ShieldResult:
    layers: tuple[LayerReport, ...]
    overflow: float          # damage that reaches the body

    @property
    def meaningful(self) -> bool:
        return any(r.absorbed > 0 or r.immune_blocked > 0 for r in self.layers)

    @property
    def absorbed(self) -> float:
        return sum(r.absorbed for r in self.layers)

    @property
    def immune_blocked(self) -> float:
        return sum(r.immune_blocked for r in self.layers)

    @property
    def broken(self) -> bool:
        return any(r.broken for r in self.layers)

    @property
    def durability(self) -> float:      # single-layer convenience
        return self.layers[0].durability if self.layers else 0.0


def resolve_shield_layers(amount: float, elements: tuple[Element, ...],
                          layers: list[tuple[Element, float]],
                          body_affinity: Element | None = None) -> ShieldResult:
    """Resolve one hit against ordered shield layers (outermost first).

    Policy (documented in README):
      * Each layer evaluates every remaining component with the matrix.
      * Components the layer is immune to are stopped completely by it, without
        durability loss, even on the hit that breaks the layer.
      * Remaining components are absorbed SIMULTANEOUSLY: if their combined
        effective damage E exceeds durability D, every component keeps the same
        unabsorbed fraction (E - D) / E of its raw share. Component order
        therefore never changes the result.
      * What passes the last layer reaches the body (re-evaluated vs the body).
    """
    remaining = dict(split_amount(amount, elements))
    reports = []
    for aff, dur in layers:
        immune = 0.0
        eff = {}
        for e, raw in remaining.items():
            if raw <= 0:
                continue
            m = multiplier(e, aff)
            if m == 0:
                immune += raw
                remaining[e] = 0.0
            else:
                eff[e] = raw * m
        total = sum(eff.values())
        if total <= 0:
            reports.append(LayerReport(aff, 0.0, immune, dur, False))
            continue
        if total <= dur:
            for e in eff:
                remaining[e] = 0.0
            reports.append(LayerReport(aff, total, immune, dur - total, False))
        else:
            keep = (total - dur) / total
            for e in eff:
                remaining[e] *= keep
            reports.append(LayerReport(aff, dur, immune, 0.0, True))
    overflow = sum(raw * multiplier(e, body_affinity) for e, raw in remaining.items())
    return ShieldResult(tuple(reports), overflow)


def resolve_shield(amount, elements, shield_affinity, durability, body_affinity=None):
    """Single-layer convenience wrapper."""
    return resolve_shield_layers(amount, elements, [(shield_affinity, durability)], body_affinity)


# ==========================================================================
# Items (equipment) and slots
# ==========================================================================
class Form(Enum):
    MELEE = "Melee"
    RANGED = "Ranged"
    DEFENSE = "Defense"


FORMS = (Form.MELEE, Form.RANGED, Form.DEFENSE)
NATIVE_ELEMENT = {ms: Element(el) for (f, el), ms in M.BASE_MOVESET.items()}


@dataclass
class Item:
    moveset: str
    elements: tuple[Element, ...]
    modifier: str | None = None
    power_mult: float = 1.0
    source: str = "base"          # base | shop | relic

    @staticmethod
    def base(form: Form, element: Element, modifier: str | None = None) -> "Item":
        return Item(M.BASE_MOVESET[(form.value, element.value)], (element,), modifier)

    @property
    def form(self) -> Form:
        return Form(M.MOVESETS[self.moveset]["form"])

    @property
    def relic(self) -> bool:
        return bool(M.MOVESETS[self.moveset].get("relic"))

    @property
    def primary(self) -> Element:
        return self.elements[0]

    @property
    def offensive(self) -> bool:
        return self.form is not Form.DEFENSE

    @property
    def dual(self) -> bool:
        return len(self.elements) > 1

    @property
    def base_name(self) -> str:
        return M.MOVESETS[self.moveset]["name"]

    @property
    def name(self) -> str:
        name = self.base_name
        if self.modifier:
            name = f"{M.MODIFIERS[self.modifier]['label']} {name}"
        native = NATIVE_ELEMENT.get(self.moveset)
        if self.relic or self.elements != (native,):
            name += " [" + "/".join(e.value for e in self.elements) + "]"
        if self.power_mult > 1.001:
            name += f" +{round((self.power_mult - 1) * 100)}%"
        return name

    @property
    def stages(self) -> int:
        return M.stage_count(self.moveset)

    def stage(self, i: int, enhanced: bool = False) -> dict:
        return M.stage_for(self.moveset, i, self.modifier, self.power_mult, enhanced)

    def copy(self) -> "Item":
        return Item(self.moveset, tuple(self.elements), self.modifier, self.power_mult, self.source)

    def describe(self) -> str:
        return M.MOVESETS[self.moveset]["desc"]


@dataclass
class Slot:
    index: int
    item: Item
    cooldown_left: float = 0.0
    fusion_donors: set[int] = field(default_factory=set)
    penalty_flash: float = 0.0    # UI: time left showing a rejection penalty

    @property
    def enhanced(self) -> bool:
        return self.index == C.ENHANCED_SLOT

    def cooldown(self) -> float:
        cd = M.base_cooldown(self.item.moveset)
        return cd * C.ENHANCED_COOLDOWN if self.enhanced else cd

    def base_power(self, stage: int = 0) -> float:
        return self.item.stage(stage, self.enhanced)["power"]

    @property
    def ready(self) -> bool:
        return self.cooldown_left <= 0.0

    def trigger(self) -> bool:
        if not self.ready:
            return False
        self.cooldown_left = self.cooldown()
        return True

    def tick(self, dt: float) -> None:
        if self.cooldown_left > 0:
            self.cooldown_left = max(0.0, self.cooldown_left - dt)
        if self.penalty_flash > 0:
            self.penalty_flash = max(0.0, self.penalty_flash - dt)

    @property
    def cooldown_fraction(self) -> float:
        cd = self.cooldown()
        return 0.0 if cd <= 0 else min(1.0, self.cooldown_left / cd)

    # 0.1 compatibility
    @property
    def ability(self) -> Item:
        return self.item


def reject_penalty(slot: Slot) -> float:
    """Bounded extra cooldown for a rejected activation of this slot."""
    p = M.base_cooldown(slot.item.moveset) * C.REJECT_PENALTY_RATIO
    return max(C.REJECT_PENALTY_MIN, min(C.REJECT_PENALTY_MAX, p))


# ==========================================================================
# Covenants (binding paths) and the Unblessed
# ==========================================================================
class Covenant(Enum):
    KHAROS = "Kharos"
    VEYRA = "Veyra"
    SYTH = "Syth"
    UNBLESSED = "Unblessed"


COVENANTS = (Covenant.KHAROS, Covenant.VEYRA, Covenant.SYTH, Covenant.UNBLESSED)
MAX_RANK = 2
# Predetermined dungeon milestones, in order. Clearing them is the ONLY way a
# covenant rank advances (PATHS_V02: no favor, no action counts).
MILESTONES = ("floor1_boss", "floor2_room2")

COVENANT_INFO: dict[Covenant, dict] = {
    Covenant.KHAROS: dict(
        title="Covenant of Kharos", element=Element.ROCK, resource="Resolve",
        quote="Stand firm, and the mountain will answer.",
        style="Guard, absorb impact, commit, release stored power.",
        forms={Form.MELEE, Form.DEFENSE},
        rule="Melee and Defense only. Must equip a Defense and a Melee ability.",
        ranks=[
            ("Stored Impact", "Each meaningful block stores 1 Resolve (max 3; at most 2 per "
             "ward). Your next melee "
             "hit that connects releases it as a shockwave of that strike's elements."),
            ("Guard Counter", "A meaningful block opens a 0.6 s counter window: start a melee "
             "ability in it to drop the ward and strike with no windup, releasing Resolve."),
            ("Fortified Release", "With Resolve stored, the enhanced slot consumes it to "
             "transform its next use: melee becomes a wide quake, ranged a charged piercing "
             "shot, defense a ward that strikes back on every block."),
        ]),
    Covenant.VEYRA: dict(
        title="Covenant of Veyra", element=Element.PAPER, resource="Glyphs",
        quote="Learn the laws, and reshape your fate.",
        style="Prepare inscriptions, connect them, release them.",
        forms={Form.RANGED, Form.DEFENSE},
        rule="Ranged and Defense only. Must equip at least two Ranged abilities.",
        ranks=[
            ("Glyphs", "Your spells leave a glyph where they land or fade (max 2, 5 s). A "
             "different ability touching a glyph detonates it with the glyph's element."),
            ("Glyph Link", "With two glyphs placed, your next spell links them into a 2.5 s "
             "ley line that strikes foes crossing it (each foe at most every 0.5 s)."),
            ("Echo Cast", "The enhanced slot consumes all glyphs and echoes its own effect "
             "from each glyph (max 2 echoes)."),
        ]),
    Covenant.SYTH: dict(
        title="Covenant of Syth", element=Element.SCISSORS, resource="Flow",
        quote="Move with purpose, and no chain will hold you.",
        style="React, reposition, chain precise strikes.",
        forms={Form.MELEE, Form.DEFENSE},
        rule="Melee and Defense only. Must equip at least two Melee abilities.",
        ranks=[
            ("Flow Window", "Dodging through an attack or parrying opens Flow for 1 s: your "
             "next ability skips its windup and starts at its follow-up stage without "
             "spending its cooldown."),
            ("Flow Step", "After a chained hit, Dash becomes a Flow Step: a short step that "
             "keeps the chain alive and ignores the dash cooldown (once per chain step)."),
            ("Flow Finisher", "After two or more chained hits, the enhanced slot becomes a "
             "finisher striking with every element used in the chain; it exposes foes hit."),
        ]),
    Covenant.UNBLESSED: dict(
        title="The Unblessed", element=None, resource="Fragments",
        quote="I will discover what lies beneath your laws.",
        style="No patron. Claim relics from fallen bosses and shape your own kit.",
        forms={Form.MELEE, Form.RANGED, Form.DEFENSE},
        rule="No restrictions. No divine ranks.",
        ranks=[
            ("Claim", "Bosses leave relics: their signature weapon, spellbook or core. "
             "Inspect, claim, equip, stash or leave them."),
            ("Consume", "Elites drop named fragments. The forge can infuse a fragment's "
             "element into an offensive item for free."),
            ("Shape", "Shop and forge offers are unrestricted by any covenant."),
        ]),
}


DEFAULT_LOADOUTS: dict[Covenant, list[Item]] = {
    Covenant.KHAROS: [Item.base(Form.MELEE, Element.ROCK), Item.base(Form.MELEE, Element.PAPER),
                      Item.base(Form.DEFENSE, Element.ROCK)],
    Covenant.VEYRA: [Item.base(Form.RANGED, Element.PAPER),
                     Item.base(Form.RANGED, Element.SCISSORS),
                     Item.base(Form.RANGED, Element.ROCK)],
    Covenant.SYTH: [Item.base(Form.MELEE, Element.SCISSORS),
                    Item.base(Form.DEFENSE, Element.SCISSORS),
                    Item.base(Form.MELEE, Element.PAPER)],
    Covenant.UNBLESSED: [Item.base(Form.MELEE, Element.ROCK),
                         Item.base(Form.RANGED, Element.SCISSORS),
                         Item.base(Form.RANGED, Element.PAPER)],
}


def default_loadout(cov: Covenant) -> list[Item]:
    return [i.copy() for i in DEFAULT_LOADOUTS[cov]]


def catalog_for(cov: Covenant) -> list[Item]:
    """Base items selectable at the loadout screen for this covenant."""
    forms = COVENANT_INFO[cov]["forms"]
    return [Item.base(f, e) for e in ELEMENTS for f in FORMS if f in forms]


def offensive_elements(items: list[Item]) -> set[Element]:
    return {e for it in items if it.offensive for e in it.elements}


def can_damage(items: list[Item], affinity: Element) -> bool:
    return any(multiplier(e, affinity) > 0 for e in offensive_elements(items))


def item_allowed(item: Item, cov: Covenant) -> str | None:
    """None if this covenant may equip the item, otherwise why not."""
    if item.relic and cov is not Covenant.UNBLESSED:
        return "Only the Unblessed can wield dungeon relics."
    if item.form not in COVENANT_INFO[cov]["forms"]:
        return f"{COVENANT_INFO[cov]['title']} forbids {item.form.value} abilities."
    return None


def validate_loadout(items: list[Item], cov: Covenant) -> list[str]:
    """Problems with a 3-item loadout (empty list = valid).

    Viability: every affinity must be damageable by some offensive element
    (dual items count both elements). Each affinity rejects exactly one
    element, so any two distinct offensive elements are enough.
    """
    errors: list[str] = []
    if len(items) != 3:
        return ["Equip exactly three abilities."]
    for it in items:
        if not 1 <= len(it.elements) <= 2 or len(set(it.elements)) != len(it.elements):
            errors.append(f"{it.name}: invalid element combination.")
        if it.form is Form.DEFENSE and it.dual:
            errors.append(f"{it.name}: wards hold one affinity.")
        why = item_allowed(it, cov)
        if why:
            errors.append(why)
    if not all(can_damage(items, a) for a in ELEMENTS):
        errors.append("Need offense covering every affinity (two different offensive elements).")
    forms = [it.form for it in items]
    if cov is Covenant.KHAROS and (Form.DEFENSE not in forms or Form.MELEE not in forms):
        errors.append("Kharos requires a Defense and a Melee ability.")
    if cov is Covenant.VEYRA and forms.count(Form.RANGED) < 2:
        errors.append("Veyra requires at least two Ranged abilities.")
    if cov is Covenant.SYTH and forms.count(Form.MELEE) < 2:
        errors.append("Syth requires at least two Melee abilities.")
    return errors


@dataclass(frozen=True)
class Fragment:
    """Tangible elite drop (Unblessed only): 'Shear Fang', 'Scribe Ink'..."""
    name: str
    element: Element
    source: str


@dataclass
class Build:
    """The run's progression state (separate from the physical body)."""
    covenant: Covenant
    slots: list[Slot]
    rank: int = 0
    milestones: list[str] = field(default_factory=list)
    gold: int = 0
    fragments: list[Fragment] = field(default_factory=list)
    inventory: list[Item] = field(default_factory=list)
    relics_claimed: list[str] = field(default_factory=list)
    bonus_max_hp: int = 0

    @staticmethod
    def new(cov: Covenant, items: list[Item]) -> "Build":
        errs = validate_loadout(items, cov)
        if errs:
            raise ValueError("; ".join(errs))
        return Build(cov, [Slot(i, it.copy()) for i, it in enumerate(items)])

    @property
    def blessed(self) -> bool:
        return self.covenant is not Covenant.UNBLESSED

    @property
    def max_hp(self) -> int:
        return C.PLAYER_HP + self.bonus_max_hp

    @property
    def items(self) -> list[Item]:
        return [s.item for s in self.slots]

    @property
    def abilities(self) -> list[Item]:      # 0.1 name
        return self.items

    def slot_power(self, i: int, stage: int = 0) -> float:
        return self.slots[i].base_power(stage)

    def donor_power(self, i: int) -> float:
        return self.slots[i].item.stage(0)["power"] * C.FUSION_STRENGTH

    def grant_milestone(self, milestone: str) -> bool:
        """The ONLY way rank advances. True if a new rank was granted."""
        if milestone not in MILESTONES or milestone in self.milestones:
            return False
        self.milestones.append(milestone)
        if not self.blessed:
            return False
        new_rank = min(MAX_RANK, sum(1 for m in MILESTONES if m in self.milestones))
        if new_rank > self.rank:
            self.rank = new_rank
            return True
        return False

    def would_be_valid(self, slot: int, item: Item) -> list[str]:
        items = list(self.items)
        items[slot] = item
        return validate_loadout(items, self.covenant)


# ==========================================================================
# Fusion (enhanced slot) descriptions
# ==========================================================================
FUSION_TABLE = {
    (Form.DEFENSE, Form.MELEE): "Reactive counter: the first meaningful block strikes back "
                                "at the attacker with {donor} ({els}).",
    (Form.DEFENSE, Form.RANGED): "Reactive bolt: the first meaningful block fires {donor} "
                                 "({els}) at the attacker.",
    (Form.DEFENSE, Form.DEFENSE): "Second layer: an inner {els} ward layer from {donor} "
                                  "sits under the main ward; each keeps its own affinity.",
    (Form.MELEE, Form.MELEE): "Follow-through: a second {els} strike from {donor} trails "
                              "the main one.",
    (Form.RANGED, Form.MELEE): "Follow-through: a {els} slash from {donor} accompanies the cast.",
    (Form.MELEE, Form.RANGED): "Arcane rider: {donor} launches a {els} bolt with the strike.",
    (Form.RANGED, Form.RANGED): "Arcane rider: {donor} adds a {els} bolt beside the cast.",
    (Form.MELEE, Form.DEFENSE): "Armoured strike: a {els} guard layer from {donor} covers "
                                "you while the strike winds up.",
    (Form.RANGED, Form.DEFENSE): "Armoured cast: a {els} guard layer from {donor} covers "
                                 "you while the cast winds up.",
}


def fusion_preview(primary: Item, donor: Item) -> str:
    text = FUSION_TABLE[(primary.form, donor.form)]
    els = "/".join(e.value for e in donor.elements)
    pct = int(C.FUSION_STRENGTH * 100)
    return text.format(donor=donor.base_name, els=els) + f" ({pct}% of {donor.base_name})"


def damage_preview(item: Item, enhanced: bool = False, stage: int = 0) -> dict[Element, tuple]:
    """Per target affinity: (label, value). Offense: damage; defense: durability cost."""
    st = item.stage(stage, enhanced)
    out = {}
    for aff in ELEMENTS:
        if item.offensive:
            res = resolve_hit(st["power"], item.elements, aff)
            out[aff] = (res.label, res.total)
        else:
            m = multiplier(aff, item.primary)   # incoming aff vs ward
            out[aff] = ("IMMUNE" if m == 0 else "WEAK" if m > 1 else "BLOCK", st["power"])
    return out


# ==========================================================================
# Room rewards (one choice after each ordinary room)
# ==========================================================================
@dataclass(frozen=True)
class Reward:
    kind: str                     # fuse | temper | mend | purse
    slot: int | None = None

    @property
    def category(self) -> str:
        return {"fuse": "fusion", "temper": "equipment", "mend": "body", "purse": "gold"}[self.kind]

    def title(self, build: Build) -> str:
        return {"fuse": f"Fuse Slot {(self.slot or 0) + 1} into Slot 3",
                "temper": f"Temper Slot {(self.slot or 0) + 1}",
                "mend": "Mend", "purse": "Purse"}[self.kind]

    def description(self, build: Build) -> str:
        if self.kind == "fuse":
            return fusion_preview(build.slots[C.ENHANCED_SLOT].item, build.slots[self.slot].item)
        if self.kind == "temper":
            return (f"{build.slots[self.slot].item.name}: +{int(C.REWARD_TEMPER * 100)}% power "
                    "(equipment upgrade).")
        if self.kind == "mend":
            return f"Heal {C.REWARD_MEND} HP."
        return f"+{C.REWARD_PURSE} gold."


def reward_problem(build: Build, r: Reward) -> str | None:
    if r.kind == "fuse":
        if r.slot not in (0, 1):
            return "Only slots 1 and 2 can fuse into slot 3."
        if r.slot in build.slots[C.ENHANCED_SLOT].fusion_donors:
            return "Already fused."
    if r.kind == "temper" and r.slot not in (0, 1, 2):
        return "No such slot."
    return None


def apply_reward(build: Build, r: Reward) -> tuple[bool, float, str]:
    problem = reward_problem(build, r)
    if problem:
        return False, 0.0, problem
    heal = 0.0
    if r.kind == "fuse":
        build.slots[C.ENHANCED_SLOT].fusion_donors.add(r.slot)
    elif r.kind == "temper":
        build.slots[r.slot].item.power_mult += C.REWARD_TEMPER
    elif r.kind == "mend":
        heal = C.REWARD_MEND
    elif r.kind == "purse":
        build.gold += C.REWARD_PURSE
    return True, heal, "ok"


def generate_rewards(build: Build, rng: random.Random, count: int = 3,
                     require_fusion: bool = False) -> list[Reward]:
    pool = [Reward("fuse", d) for d in (0, 1)] + [Reward("temper", i) for i in range(3)]
    pool += [Reward("mend"), Reward("purse")]
    pool = [r for r in pool if reward_problem(build, r) is None]
    by_cat: dict[str, list[Reward]] = {}
    for r in pool:
        by_cat.setdefault(r.category, []).append(r)
    cats = sorted(by_cat)
    rng.shuffle(cats)
    if require_fusion and "fusion" in cats:
        cats.remove("fusion")
        cats.insert(0, "fusion")
    chosen = [rng.choice(by_cat[c]) for c in cats[:count]]
    while len(chosen) < count:
        chosen.append(Reward("mend"))
    return chosen
