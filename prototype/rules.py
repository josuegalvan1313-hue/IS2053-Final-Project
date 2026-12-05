"""Pure game rules for Prototype 0.1 — no pygame imports, unit-testable.

Covers: the universal Rock/Paper/Scissors damage matrix, mixed-element damage,
shield resolution, the nine-ability catalog, slots (including the enhanced third
slot and fusion links), loadout validation, allegiances / blessings, Divine
Favor, Dungeon Essence and room rewards.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from . import config as C


# ==========================================================================
# Elements and the damage matrix
# ==========================================================================
class Element(Enum):
    ROCK = "Rock"
    PAPER = "Paper"
    SCISSORS = "Scissors"


ELEMENTS = (Element.ROCK, Element.PAPER, Element.SCISSORS)

# Rows: attacker element. Columns: target affinity. (COMBAT.md)
MATRIX: dict[Element, dict[Element, float]] = {
    Element.ROCK: {Element.ROCK: 1.0, Element.PAPER: 0.0, Element.SCISSORS: 2.0},
    Element.PAPER: {Element.ROCK: 2.0, Element.PAPER: 1.0, Element.SCISSORS: 0.0},
    Element.SCISSORS: {Element.ROCK: 0.0, Element.PAPER: 2.0, Element.SCISSORS: 1.0},
}


class Outcome(Enum):
    IMMUNE = "immune"
    NORMAL = "normal"
    CRITICAL = "critical"


def multiplier(attacker: Element, target: Element | None) -> float:
    """Damage multiplier. A target with no affinity (the player body) is neutral."""
    if target is None:
        return 1.0
    return MATRIX[attacker][target]


def outcome_of(mult: float) -> Outcome:
    if mult <= 0:
        return Outcome.IMMUNE
    if mult > 1:
        return Outcome.CRITICAL
    return Outcome.NORMAL


def split_amount(amount: float, elements: tuple[Element, ...]) -> list[tuple[Element, float]]:
    """Split raw damage evenly across the (unique) element components."""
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

    @property
    def amount(self) -> float:
        return self.raw * self.mult

    @property
    def outcome(self) -> Outcome:
        return outcome_of(self.mult)


@dataclass(frozen=True)
class DamageResult:
    components: tuple[Component, ...]

    @property
    def total(self) -> float:
        # No rounding here; round only for display.
        return sum(c.amount for c in self.components)

    @property
    def immune(self) -> bool:
        return all(c.mult == 0 for c in self.components)

    @property
    def critical(self) -> bool:
        return any(c.mult > 1 for c in self.components)

    @property
    def partially_immune(self) -> bool:
        return not self.immune and any(c.mult == 0 for c in self.components)


def resolve_damage(amount: float, elements: tuple[Element, ...],
                   target_affinity: Element | None) -> DamageResult:
    """Evaluate each element component individually, then sum (COMBAT.md)."""
    comps = tuple(Component(e, raw, multiplier(e, target_affinity))
                  for e, raw in split_amount(amount, elements))
    return DamageResult(comps)


@dataclass(frozen=True)
class ShieldResult:
    absorbed: float          # effective damage removed from durability
    immune_blocked: float    # raw damage of components the shield is immune to
    overflow: float          # damage that reaches the body behind the shield
    durability: float        # durability after the hit
    broken: bool

    @property
    def meaningful(self) -> bool:
        """A block that actually stopped damage (used for favor)."""
        return self.absorbed > 0 or self.immune_blocked > 0


def resolve_shield(amount: float, elements: tuple[Element, ...], shield_affinity: Element,
                   durability: float, body_affinity: Element | None = None) -> ShieldResult:
    """Shields obey the same matrix as everything else.

    Overflow policy (documented in prototype/README.md): each component is
    evaluated against the shield affinity. Immune components are blocked without
    durability loss. Other components consume durability equal to their
    effective damage. If a component's effective damage exceeds the remaining
    durability, the unabsorbed FRACTION of that component's raw damage passes
    through and is re-evaluated against the body (neutral for the player).
    """
    dur = durability
    absorbed = immune = overflow = 0.0
    for element, raw in split_amount(amount, elements):
        m = multiplier(element, shield_affinity)
        if m == 0:
            immune += raw
            continue
        eff = raw * m
        if eff <= dur:
            dur -= eff
            absorbed += eff
        else:
            passed_fraction = (eff - dur) / eff
            absorbed += dur
            dur = 0.0
            overflow += raw * passed_fraction * multiplier(element, body_affinity)
    return ShieldResult(absorbed, immune, overflow, dur, dur <= 0)


# ==========================================================================
# Abilities
# ==========================================================================
class Form(Enum):
    MELEE = "Melee"
    RANGED = "Ranged"
    DEFENSE = "Defense"


FORMS = (Form.MELEE, Form.RANGED, Form.DEFENSE)

CATALOG: dict[tuple[Form, Element], str] = {
    (Form.MELEE, Element.ROCK): "Rock Fists",
    (Form.RANGED, Element.ROCK): "Boulder",
    (Form.DEFENSE, Element.ROCK): "Stone Shield",
    (Form.MELEE, Element.PAPER): "Paper Cut",
    (Form.RANGED, Element.PAPER): "Paper Spell",
    (Form.DEFENSE, Element.PAPER): "Paper Shield",
    (Form.MELEE, Element.SCISSORS): "Scissor Blade",
    (Form.RANGED, Element.SCISSORS): "Arcane Slash",
    (Form.DEFENSE, Element.SCISSORS): "Scissor Parry",
}
# Stable order used by the loadout menu.
CATALOG_ORDER: list[tuple[Form, Element]] = [(f, e) for e in ELEMENTS for f in FORMS]

FORM_BASE = {Form.MELEE: C.MELEE, Form.RANGED: C.RANGED, Form.DEFENSE: C.DEFENSE}


@dataclass(frozen=True)
class Ability:
    form: Form
    elements: tuple[Element, ...]   # primary first; 1 or 2 unique elements

    @staticmethod
    def of(form: Form, element: Element) -> "Ability":
        return Ability(form, (element,))

    @property
    def primary(self) -> Element:
        return self.elements[0]

    @property
    def offensive(self) -> bool:
        return self.form is not Form.DEFENSE

    @property
    def name(self) -> str:
        base = CATALOG[(self.form, self.primary)]
        if len(self.elements) > 1:
            return base + " +" + "/".join(e.value for e in self.elements[1:])
        return base

    def with_primary(self, element: Element) -> "Ability":
        rest = tuple(e for e in self.elements[1:] if e is not element)
        return Ability(self.form, (element,) + rest)

    def with_extra(self, element: Element) -> "Ability":
        if element in self.elements:
            raise ValueError("element already present")
        return Ability(self.form, self.elements + (element,))


@dataclass
class Slot:
    index: int
    ability: Ability
    power_mult: float = 1.0
    cooldown_mult: float = 1.0
    cooldown_left: float = 0.0
    fusion_donors: set[int] = field(default_factory=set)  # only used by the enhanced slot

    @property
    def enhanced(self) -> bool:
        return self.index == C.ENHANCED_SLOT

    def unenhanced_power(self) -> float:
        return FORM_BASE[self.ability.form]["power"] * self.power_mult

    def base_power(self) -> float:
        p = self.unenhanced_power()
        return p * C.ENHANCED_POWER if self.enhanced else p

    def cooldown(self) -> float:
        cd = FORM_BASE[self.ability.form]["cooldown"] * self.cooldown_mult
        return cd * C.ENHANCED_COOLDOWN if self.enhanced else cd

    @property
    def ready(self) -> bool:
        return self.cooldown_left <= 0.0

    def trigger(self) -> bool:
        """Start this slot's cooldown. Returns False if still cooling down."""
        if not self.ready:
            return False
        self.cooldown_left = self.cooldown()
        return True

    def tick(self, dt: float) -> None:
        if self.cooldown_left > 0:
            self.cooldown_left = max(0.0, self.cooldown_left - dt)

    @property
    def cooldown_fraction(self) -> float:
        cd = self.cooldown()
        return 0.0 if cd <= 0 else min(1.0, self.cooldown_left / cd)


# ==========================================================================
# Allegiances / blessings
# ==========================================================================
class Allegiance(Enum):
    ROCK = "Rock"
    PAPER = "Paper"
    SCISSORS = "Scissors"
    UNBLESSED = "Unblessed"


ALLEGIANCES = (Allegiance.ROCK, Allegiance.PAPER, Allegiance.SCISSORS, Allegiance.UNBLESSED)

BLESSING_INFO = {
    Allegiance.ROCK: dict(
        god="Kharos", title="Pact of Kharos", element=Element.ROCK,
        quote="Stand firm, and the mountain will answer.",
        rule="Must equip a Defense ability.",
        bonus="+20 max HP, shields +20% durability.",
        favor="Favor: meaningful blocks.",
        evolution="Evolution: shields +60% durability, +0.5s duration."),
    Allegiance.PAPER: dict(
        god="Veyra", title="Pact of Veyra", element=Element.PAPER,
        quote="Learn the laws, and reshape your fate.",
        rule="Must equip a Ranged ability.",
        bonus="Ranged magic +10% damage.",
        favor="Favor: elemental criticals and fusion hits.",
        evolution="Evolution: ranged +35% damage, fusion strength 75%."),
    Allegiance.SCISSORS: dict(
        god="Syth", title="Pact of Syth", element=Element.SCISSORS,
        quote="Move with purpose, and no chain will hold you.",
        rule="Duelist: no Ranged abilities (melee offense only).",
        bonus="+12% movement speed.",
        favor="Favor: melee hits and dash dodges.",
        evolution="Evolution: +25% speed, dash cooldown -40%."),
    Allegiance.UNBLESSED: dict(
        god="None", title="Unblessed", element=None,
        quote="I will discover what lies beneath your laws.",
        rule="No restrictions. No divine benefit.",
        bonus="Earn Dungeon Essence from kills and cleared rooms.",
        favor="Essence threshold unlocks one forbidden upgrade.",
        evolution="Forbidden: dual affinity, siphon or abyssal edge."),
}

FAVOR_SOURCES = {
    Allegiance.ROCK: {"block", "room_clear"},
    Allegiance.PAPER: {"crit", "fusion_hit", "room_clear"},
    Allegiance.SCISSORS: {"melee_hit", "dodge", "room_clear"},
    Allegiance.UNBLESSED: set(),
}


@dataclass(frozen=True)
class Mods:
    melee: float = 1.0
    ranged: float = 1.0
    shield: float = 1.0
    shield_life_bonus: float = 0.0
    fusion_strength: float = C.FUSION_STRENGTH
    move: float = 1.0
    dash_cooldown: float = 1.0
    max_hp_bonus: int = 0


def blessing_mods(allegiance: Allegiance, evolved: bool) -> Mods:
    if allegiance is Allegiance.ROCK:
        return Mods(shield=1.6 if evolved else 1.2,
                    shield_life_bonus=0.5 if evolved else 0.0, max_hp_bonus=20)
    if allegiance is Allegiance.PAPER:
        return Mods(ranged=1.35 if evolved else 1.1,
                    fusion_strength=0.75 if evolved else C.FUSION_STRENGTH)
    if allegiance is Allegiance.SCISSORS:
        return Mods(move=1.25 if evolved else 1.12, dash_cooldown=0.6 if evolved else 1.0)
    return Mods()


DEFAULT_LOADOUTS: dict[Allegiance, list[Ability]] = {
    Allegiance.ROCK: [Ability.of(Form.MELEE, Element.ROCK),
                      Ability.of(Form.RANGED, Element.PAPER),
                      Ability.of(Form.DEFENSE, Element.ROCK)],
    Allegiance.PAPER: [Ability.of(Form.RANGED, Element.PAPER),
                       Ability.of(Form.MELEE, Element.SCISSORS),
                       Ability.of(Form.RANGED, Element.ROCK)],
    Allegiance.SCISSORS: [Ability.of(Form.MELEE, Element.SCISSORS),
                          Ability.of(Form.MELEE, Element.PAPER),
                          Ability.of(Form.MELEE, Element.ROCK)],
    Allegiance.UNBLESSED: [Ability.of(Form.MELEE, Element.ROCK),
                           Ability.of(Form.RANGED, Element.SCISSORS),
                           Ability.of(Form.RANGED, Element.PAPER)],
}


def offensive_elements(abilities: list[Ability]) -> set[Element]:
    return {e for a in abilities if a.offensive for e in a.elements}


def can_damage(abilities: list[Ability], affinity: Element) -> bool:
    """True if at least one offensive element deals non-zero damage to affinity."""
    return any(multiplier(e, affinity) > 0 for e in offensive_elements(abilities))


def validate_loadout(abilities: list[Ability], allegiance: Allegiance) -> list[str]:
    """Return human-readable problems; an empty list means the loadout is valid.

    Completability guarantee: two distinct offensive elements always include one
    that damages any single affinity (each affinity is immune to exactly one
    element), so no room can become impossible.
    """
    errors: list[str] = []
    if len(abilities) != 3:
        errors.append("Equip exactly three abilities.")
        return errors
    for a in abilities:
        if not 1 <= len(a.elements) <= 2 or len(set(a.elements)) != len(a.elements):
            errors.append(f"{a.name}: invalid element combination.")
        if a.form is Form.DEFENSE and len(a.elements) > 1:
            errors.append(f"{a.name}: shields hold one affinity.")
    if len(offensive_elements(abilities)) < 2:
        errors.append("Need two different offensive elements (so every foe can be hurt).")
    forms = [a.form for a in abilities]
    if allegiance is Allegiance.ROCK and Form.DEFENSE not in forms:
        errors.append("Kharos requires a Defense ability.")
    if allegiance is Allegiance.PAPER and Form.RANGED not in forms:
        errors.append("Veyra requires a Ranged ability.")
    if allegiance is Allegiance.SCISSORS and Form.RANGED in forms:
        errors.append("Syth's duelists cannot equip Ranged abilities.")
    return errors


# ==========================================================================
# Build: the run's progression state (separate from the physical body)
# ==========================================================================
@dataclass
class Build:
    allegiance: Allegiance
    slots: list[Slot]
    favor: float = 0.0
    essence: float = 0.0
    evolved: bool = False
    forbidden_taken: bool = False
    forbidden_pending: bool = False
    siphon: bool = False
    damage_mult: float = 1.0
    bonus_max_hp: int = 0

    @staticmethod
    def new(allegiance: Allegiance, abilities: list[Ability]) -> "Build":
        errs = validate_loadout(abilities, allegiance)
        if errs:
            raise ValueError("; ".join(errs))
        return Build(allegiance, [Slot(i, a) for i, a in enumerate(abilities)])

    # ---- derived values -------------------------------------------------
    @property
    def mods(self) -> Mods:
        return blessing_mods(self.allegiance, self.evolved)

    @property
    def max_hp(self) -> int:
        return C.PLAYER_HP + self.mods.max_hp_bonus + self.bonus_max_hp

    @property
    def abilities(self) -> list[Ability]:
        return [s.ability for s in self.slots]

    def _form_mult(self, form: Form) -> float:
        m = self.mods
        if form is Form.MELEE:
            return m.melee * self.damage_mult
        if form is Form.RANGED:
            return m.ranged * self.damage_mult
        return m.shield

    def slot_power(self, i: int) -> float:
        s = self.slots[i]
        return s.base_power() * self._form_mult(s.ability.form)

    def donor_power(self, i: int) -> float:
        """Fusion secondary strength: a fraction of the donor's (unenhanced) effect."""
        s = self.slots[i]
        return s.unenhanced_power() * self._form_mult(s.ability.form) * self.mods.fusion_strength

    def shield_life(self) -> float:
        return C.DEFENSE["life"] + self.mods.shield_life_bonus

    # ---- divine favor / dungeon essence ---------------------------------
    @property
    def blessed(self) -> bool:
        return self.allegiance is not Allegiance.UNBLESSED

    def gain_favor(self, event: str) -> bool:
        """Add favor for an event if the patron values it. True when evolution triggers."""
        if self.evolved or event not in FAVOR_SOURCES[self.allegiance]:
            return False
        self.favor = min(C.FAVOR_THRESHOLD, self.favor + C.FAVOR[event])
        if self.favor >= C.FAVOR_THRESHOLD:
            self.evolved = True
            return True
        return False

    def gain_essence(self, amount: float) -> bool:
        """Unblessed only. True when the forbidden upgrade becomes available."""
        if self.blessed or self.forbidden_taken or self.forbidden_pending:
            return False
        self.essence = min(C.ESSENCE_THRESHOLD, self.essence + amount)
        if self.essence >= C.ESSENCE_THRESHOLD:
            self.forbidden_pending = True
            return True
        return False

    @property
    def progress(self) -> float:
        if self.blessed:
            return self.favor / C.FAVOR_THRESHOLD
        return self.essence / C.ESSENCE_THRESHOLD


# ==========================================================================
# Rewards
# ==========================================================================
@dataclass(frozen=True)
class Reward:
    kind: str                     # empower quicken attune fuse vitality recover dual siphon abyssal
    slot: int | None = None
    element: Element | None = None

    @property
    def category(self) -> str:
        return {"empower": "stats", "quicken": "stats", "attune": "affinity",
                "fuse": "fusion", "vitality": "body", "recover": "body"}.get(self.kind, "forbidden")

    def title(self, build: Build) -> str:
        slot_name = f"Slot {self.slot + 1}" if self.slot is not None else ""
        return {
            "empower": f"Empower {slot_name}",
            "quicken": f"Quicken {slot_name}",
            "attune": f"Attune {slot_name}: {self.element.value if self.element else ''}",
            "fuse": f"Fuse Slot {(self.slot or 0) + 1} into Slot 3",
            "vitality": "Vitality",
            "recover": "Recover",
            "dual": f"Dual Affinity: {slot_name}",
            "siphon": "Essence Siphon",
            "abyssal": "Abyssal Edge",
        }[self.kind]

    def description(self, build: Build) -> str:
        ab = build.slots[self.slot].ability if self.slot is not None else None
        if self.kind == "empower":
            return f"{ab.name}: +{int(C.REWARD_POWER * 100)}% power."
        if self.kind == "quicken":
            return f"{ab.name}: cooldown -{int(round((1 - C.REWARD_HASTE) * 100))}%."
        if self.kind == "attune":
            return f"{ab.name} becomes {CATALOG[(ab.form, self.element)]}."
        if self.kind == "fuse":
            return (f"Slot 3 also releases {ab.name} at "
                    f"{int(build.mods.fusion_strength * 100)}% (no extra cooldown).")
        if self.kind == "vitality":
            return f"+{C.REWARD_VITALITY} max HP and heal {C.REWARD_VITALITY}."
        if self.kind == "recover":
            return f"Heal {C.REWARD_RECOVER} HP."
        if self.kind == "dual":
            return f"{ab.name} also strikes as {self.element.value} (damage split)."
        if self.kind == "siphon":
            return f"Heal {C.SIPHON_HEAL} HP whenever a foe falls."
        if self.kind == "abyssal":
            return f"All attacks +{int(C.ABYSSAL_DAMAGE * 100)}% damage."
        return ""


def _abilities_after(build: Build, reward: Reward) -> list[Ability]:
    abilities = list(build.abilities)
    if reward.kind == "attune":
        abilities[reward.slot] = abilities[reward.slot].with_primary(reward.element)
    elif reward.kind == "dual":
        abilities[reward.slot] = abilities[reward.slot].with_extra(reward.element)
    return abilities


def reward_problem(build: Build, reward: Reward) -> str | None:
    """None if the reward can be applied now, otherwise why not."""
    k = reward.kind
    if k in ("empower", "quicken", "attune", "dual") and reward.slot not in (0, 1, 2):
        return "No such slot."
    if k == "attune":
        if reward.element is build.slots[reward.slot].ability.primary:
            return "Already that element."
    if k == "dual":
        ab = build.slots[reward.slot].ability
        if ab.form is Form.DEFENSE:
            return "Shields hold one affinity."
        if len(ab.elements) >= 2 or reward.element in ab.elements:
            return "Ability already dual."
    if k in ("attune", "dual"):
        errs = validate_loadout(_abilities_after(build, reward), build.allegiance)
        if errs:
            return errs[0]
    if k == "fuse":
        if reward.slot not in (0, 1):
            return "Only slots 1 and 2 can fuse into slot 3."
        if reward.slot in build.slots[C.ENHANCED_SLOT].fusion_donors:
            return "Already fused."
    if k in ("dual", "siphon", "abyssal") and build.forbidden_taken:
        return "Forbidden power already claimed."
    if k == "siphon" and build.siphon:
        return "Already siphoning."
    return None


def apply_reward(build: Build, reward: Reward) -> tuple[bool, float, str]:
    """Apply a reward. Returns (ok, heal_amount, message). Never raises on bad input."""
    problem = reward_problem(build, reward)
    if problem:
        return False, 0.0, problem
    heal = 0.0
    k = reward.kind
    if k == "empower":
        build.slots[reward.slot].power_mult += C.REWARD_POWER
    elif k == "quicken":
        build.slots[reward.slot].cooldown_mult *= C.REWARD_HASTE
    elif k in ("attune", "dual"):
        build.slots[reward.slot].ability = _abilities_after(build, reward)[reward.slot]
    elif k == "fuse":
        build.slots[C.ENHANCED_SLOT].fusion_donors.add(reward.slot)
    elif k == "vitality":
        build.bonus_max_hp += C.REWARD_VITALITY
        heal = C.REWARD_VITALITY
    elif k == "recover":
        heal = C.REWARD_RECOVER
    elif k == "siphon":
        build.siphon = True
    elif k == "abyssal":
        build.damage_mult += C.ABYSSAL_DAMAGE
    if k in ("dual", "siphon", "abyssal"):
        build.forbidden_taken = True
        build.forbidden_pending = False
    return True, heal, "ok"


def reward_pool(build: Build) -> list[Reward]:
    pool: list[Reward] = []
    for i in range(3):
        pool.append(Reward("empower", i))
        pool.append(Reward("quicken", i))
        for e in ELEMENTS:
            pool.append(Reward("attune", i, e))
    for d in (0, 1):
        pool.append(Reward("fuse", d))
    pool.append(Reward("vitality"))
    return [r for r in pool if reward_problem(build, r) is None]


def generate_rewards(build: Build, rng: random.Random, count: int = 3,
                     require_fusion: bool = False) -> list[Reward]:
    """Pick `count` valid rewards from distinct categories where possible.

    Always returns `count` cards: if the valid pool runs dry, "Recover" fills in,
    so the reward screen can never softlock.
    """
    pool = reward_pool(build)
    by_cat: dict[str, list[Reward]] = {}
    for r in pool:
        by_cat.setdefault(r.category, []).append(r)
    cats = sorted(by_cat)
    rng.shuffle(cats)
    if require_fusion and "fusion" in cats:
        cats.remove("fusion")
        cats.insert(0, "fusion")
    chosen: list[Reward] = []
    for cat in cats:
        if len(chosen) >= count:
            break
        chosen.append(rng.choice(by_cat[cat]))
    leftovers = [r for r in pool if r not in chosen]
    rng.shuffle(leftovers)
    while len(chosen) < count and leftovers:
        chosen.append(leftovers.pop())
    while len(chosen) < count:
        chosen.append(Reward("recover"))
    return chosen


def generate_forbidden(build: Build, rng: random.Random) -> list[Reward]:
    """Up to three forbidden options for the Unblessed; always at least one."""
    duals = [Reward("dual", i, e) for i in range(3) for e in ELEMENTS]
    duals = [r for r in duals if reward_problem(build, r) is None]
    options: list[Reward] = []
    if duals:
        options.append(rng.choice(duals))
    for kind in ("siphon", "abyssal"):
        r = Reward(kind)
        if reward_problem(build, r) is None:
            options.append(r)
    return options
