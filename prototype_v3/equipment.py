"""V3 equipment data (pure, no pygame).

Disciplines (owner decision, COMBAT_V03.md): Scissors = physical fantasy
WEAPONS, Rock = DEFENSIVE equipment, Paper = SPELLS. They describe what an
item does, not a damage element: there is no elemental matrix and no target
is immune because of its discipline.

Weapons are repeatable stage sequences gated only by windup / active /
recovery (no generic weapon cooldown). Spells have casting timings and their
own cooldowns. The shield guards while held, with a bounded guard meter and
an initial parry window. All numbers are first-pass and experimental.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Discipline(Enum):
    WEAPON = "Scissors"      # physical fantasy weapons
    DEFENSE = "Rock"         # shields and guards
    MAGIC = "Paper"          # spells


@dataclass(frozen=True)
class Stage:
    name: str
    windup: float            # anticipation: telegraphed, interruptible
    active: float            # hitbox live
    recovery: float          # commitment after the swing
    follow: float            # window (from end of active) to press the next stage; 0 = last
    damage: float
    guard_damage: float      # guard meter drained when blocked
    reach: float
    half_angle: float        # degrees
    knockback: float = 0.0
    lunge: float = 0.0       # px moved forward during active
    armor: float = 0.0       # hits below this damage do not interrupt windup/active (still hurt)
    hitstun: float = 0.22    # stun inflicted on a damaged target (V0.3.1: weapon-specific)
    whiff_recovery: float = 0.0  # extra recovery when the swing touches nobody (V0.3.1)
    track: float = 8.0       # max turn rate (rad/s) while winding up; locked once active (V0.3.1)


@dataclass(frozen=True)
class Weapon:
    key: str
    name: str
    desc: str
    stages: tuple[Stage, ...]
    discipline: Discipline = Discipline.WEAPON


@dataclass(frozen=True)
class Shield:
    key: str
    name: str
    desc: str
    half_angle: float = 75.0     # frontal guard arc (degrees)
    parry_window: float = 0.18
    discipline: Discipline = Discipline.DEFENSE


@dataclass(frozen=True)
class Spell:
    key: str
    name: str
    desc: str
    kind: str                # bolt | glyph
    windup: float            # exposed casting time (a weapon hit interrupts it)
    recovery: float
    cooldown: float
    damage: float
    guard_damage: float = 0.0
    chip: float = 0.0        # fraction of damage that passes an ordinary guard
    unblockable: bool = False  # bypasses guard (must be dodged)
    speed: float = 0.0
    radius: float = 5.0
    life: float = 1.2
    range: float = 0.0
    delay: float = 0.0
    discipline: Discipline = Discipline.MAGIC


SWIFT_BLADE = Weapon(
    "swift", "Swift Blade",
    "Short reach (32-42 px). Three quick cuts ending in a lunging thrust. Light hits stun "
    "only briefly, so each cut leaves a gap to answer; missing adds recovery.",
    (
        Stage("Cut", 0.16, 0.07, 0.20, 0.30, 8, 10, 32, 45, knockback=70, lunge=6,
              hitstun=0.14, whiff_recovery=0.12, track=7.0),
        Stage("Cross Cut", 0.13, 0.07, 0.22, 0.30, 8, 10, 32, 50, knockback=70, lunge=6,
              hitstun=0.14, whiff_recovery=0.12, track=7.0),
        Stage("Thrust", 0.18, 0.09, 0.40, 0.0, 14, 18, 42, 20, knockback=200, lunge=24,
              hitstun=0.28, whiff_recovery=0.25, track=5.0),
    ))

HEAVY_BLADE = Weapon(
    "heavy", "Heavy Blade",
    "Long reach (56-58 px). Two slow, wide swings with big damage, long stun and knockback "
    "that pushes foes back out of range. Crushes guards. Committed swings are armoured: hits "
    "under 15 damage hurt but do not interrupt them. A miss is very costly.",
    (
        Stage("Cleave", 0.40, 0.12, 0.45, 0.40, 22, 40, 56, 70, knockback=230, armor=15,
              hitstun=0.32, whiff_recovery=0.25, track=3.5),
        Stage("Sweep", 0.34, 0.14, 0.60, 0.0, 28, 55, 58, 110, knockback=280, lunge=10,
              armor=15, hitstun=0.38, whiff_recovery=0.30, track=3.0),
    ))

KITE_SHIELD = Shield(
    "kite", "Kite Shield",
    "Hold to guard the front (75 deg each side). The first 0.18 s of raising it parries: "
    "a parried attacker is exposed. Blocking drains the guard meter; empty = guard break.")

ARCANE_BOLT = Spell(
    "bolt", "Arcane Bolt",
    "Direct magical bolt. Blocked by a guard, but 40% of its damage chips through and it "
    "drains guard heavily.",
    "bolt", windup=0.32, recovery=0.25, cooldown=2.4, damage=14, guard_damage=30, chip=0.4,
    speed=320, radius=5, life=1.2)

RUNE_GLYPH = Spell(
    "glyph", "Rune Glyph",
    "Clearly telegraphed delayed rune at the cursor. It rises from the floor, so a raised "
    "guard does not stop it: dash out of the circle.",
    "glyph", windup=0.28, recovery=0.30, cooldown=5.0, damage=24, unblockable=True,
    radius=30, range=190, delay=0.85)

WEAPONS = {w.key: w for w in (SWIFT_BLADE, HEAVY_BLADE)}
SHIELDS = {s.key: s for s in (KITE_SHIELD,)}
SPELLS = {s.key: s for s in (ARCANE_BOLT, RUNE_GLYPH)}
# V1: display-name -> weapon registry used by the AI for public equipment knowledge.
# Campaign weapons (gear.py) register here too, so AI style never depends on names.
WEAPON_BY_NAME = {w.name: w for w in WEAPONS.values()}


def weapon_is_heavy(name: str) -> bool:
    w = WEAPON_BY_NAME.get(name)
    return w.key == "heavy" if w is not None else name.startswith("Heavy")


@dataclass
class Loadout:
    weapon: Weapon = SWIFT_BLADE
    shield: Shield = KITE_SHIELD
    spells: tuple[Spell, ...] = field(default_factory=lambda: (ARCANE_BOLT, RUNE_GLYPH))

    @staticmethod
    def of(weapon_key: str) -> "Loadout":
        return Loadout(WEAPONS[weapon_key])

    def describe(self) -> str:
        return f"{self.weapon.name} + {self.shield.name} + " + " + ".join(s.name for s in self.spells)
