"""Campaign equipment runtime (V1, no pygame).

Maps the authored equipment.json ids onto the shared V3.1 data types
(`Weapon`/`Stage`, `Shield`, `Spell`). Legacy ids keep their V3.1 timing and
hitboxes (swift/heavy/kite/bolt/glyph); campaign labels come from the data.

Four fixed slots: weapon, rock, spell Q, spell E. The rock slot is a capability
check: only the Kite Shield and Bastion's Aegis can guard/parry. The Boulder
Wall and Runestone Slingshot are activated with RMB through the ordinary spell
action pipeline (a third, hidden spell index) so they get windup, recovery and
cooldown from the same code as every other action.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .equipment import (ARCANE_BOLT, HEAVY_BLADE, KITE_SHIELD, RUNE_GLYPH, SWIFT_BLADE,
                        WEAPON_BY_NAME, Loadout, Shield, Spell, Stage, Weapon)
from . import content

# ---------------------------------------------------------------- weapons
SWORD = Weapon("swift", "Wayfarer's Sword", SWIFT_BLADE.desc, SWIFT_BLADE.stages)
HAMMER = Weapon("heavy", "Granite Hammer", HEAVY_BLADE.desc, HEAVY_BLADE.stages)
SPEAR = Weapon(
    "spear", "Astral Spear",
    "Narrow, elongated reach (62-70 px). Two deliberate thrusts; poor at close range.",
    (
        Stage("Lance", 0.22, 0.08, 0.30, 0.32, 10, 14, 62, 14, knockback=120, lunge=10,
              hitstun=0.20, whiff_recovery=0.18, track=5.0),
        Stage("Sky Thrust", 0.26, 0.10, 0.45, 0.0, 15, 22, 70, 10, knockback=210, lunge=18,
              hitstun=0.30, whiff_recovery=0.25, track=4.0),
    ))
SWORD_QUICK = Weapon(
    "swift", "Wayfarer's Sword (Quickstep)",
    "Quickstep Rune: compact two-stage sequence with a long stepping thrust.",
    (
        Stage("Quick Cut", 0.12, 0.06, 0.20, 0.28, 7, 9, 30, 50, knockback=60, lunge=8,
              hitstun=0.13, whiff_recovery=0.12, track=7.5),
        Stage("Step Thrust", 0.14, 0.08, 0.36, 0.0, 12, 16, 40, 18, knockback=190, lunge=34,
              hitstun=0.26, whiff_recovery=0.22, track=5.0),
    ))
SPEAR_QUICK = Weapon(
    "spear", "Astral Spear (Quickstep)",
    "Quickstep Rune: a short jab chained into a dashing lunge.",
    (
        Stage("Jab", 0.14, 0.06, 0.22, 0.28, 8, 10, 54, 14, knockback=90, lunge=6,
              hitstun=0.16, whiff_recovery=0.14, track=6.0),
        Stage("Comet Lunge", 0.18, 0.10, 0.40, 0.0, 13, 18, 66, 12, knockback=200, lunge=40,
              hitstun=0.28, whiff_recovery=0.24, track=4.5),
    ))
ILYAN_EDGE = Weapon(
    "champion_blade", "Ilyan's Edge",
    "Relic sword: three-stage severing sequence; the final lunge releases an ethereal echo.",
    (
        Stage("Severing Cut", 0.15, 0.07, 0.22, 0.30, 9, 11, 36, 48, knockback=70, lunge=6,
              hitstun=0.15, whiff_recovery=0.12, track=7.0),
        Stage("Rising Arc", 0.14, 0.08, 0.24, 0.30, 9, 11, 36, 60, knockback=80, lunge=6,
              hitstun=0.15, whiff_recovery=0.12, track=7.0),
        Stage("Ilyan's Lunge", 0.20, 0.10, 0.42, 0.0, 15, 20, 46, 20, knockback=220, lunge=30,
              hitstun=0.28, whiff_recovery=0.26, track=5.0),
    ))
ILYAN_SEVERED = Weapon(
    "champion_blade", "Severed Edge",
    "Phase two sequence: four short cuts with a heavy final arc.",
    (
        Stage("Cut I", 0.13, 0.06, 0.20, 0.28, 7, 9, 34, 45, knockback=60, lunge=6,
              hitstun=0.13, whiff_recovery=0.12, track=7.5),
        Stage("Cut II", 0.12, 0.06, 0.20, 0.28, 7, 9, 34, 45, knockback=60, lunge=6,
              hitstun=0.13, whiff_recovery=0.12, track=7.5),
        Stage("Cut III", 0.12, 0.06, 0.22, 0.28, 7, 9, 34, 45, knockback=60, lunge=6,
              hitstun=0.13, whiff_recovery=0.12, track=7.5),
        Stage("Severing Arc", 0.24, 0.10, 0.50, 0.0, 16, 24, 44, 80, knockback=240, lunge=14,
              hitstun=0.30, whiff_recovery=0.28, track=4.0),
    ))
for _w in (SWORD, HAMMER, SPEAR, SWORD_QUICK, SPEAR_QUICK, ILYAN_EDGE, ILYAN_SEVERED):
    WEAPON_BY_NAME[_w.name] = _w

WEAPONS = {"swift": SWORD, "heavy": HAMMER, "spear": SPEAR, "champion_blade": ILYAN_EDGE}
QUICK = {"swift": SWORD_QUICK, "spear": SPEAR_QUICK}

# ---------------------------------------------------------------- rock slot
AEGIS = Shield("bastion_shield", "Bastion's Aegis",
               "Relic shield: guard and parry; a parry grants one temporary ward.")
GUARD_ITEMS = {"kite": KITE_SHIELD, "bastion_shield": AEGIS}
WALL = Spell("wall", "Boulder Wall", "RMB: raise a temporary stationary barrier ahead "
             "(blocks bolts and swing line of sight). No guard or parry.",
             "wall", windup=0.18, recovery=0.20, cooldown=6.0, damage=0, life=3.0)
SLING = Spell("sling", "Runestone Slingshot", "RMB: launch a floating runestone through "
              "the shared bolt effect. No guard or parry.",
              "sling", windup=0.22, recovery=0.28, cooldown=1.6, damage=9, guard_damage=12,
              chip=0.3, speed=360, radius=4, life=0.9)
ROCK_ACTIONS = {"wall": WALL, "sling": SLING}

# ---------------------------------------------------------------- spells
FROST_RING = Spell("frost_ring", "Frost Ring", "Short-lived ice ring around you; one contact "
                   "per target. Unblockable, so dash out of it.", "ring", windup=0.22,
                   recovery=0.30, cooldown=5.5, damage=14, unblockable=True, radius=48,
                   delay=0.25)
STARFALL = Spell("starfall", "Starfall", "Large, slow, clearly telegraphed celestial circle "
                 "at the cursor.", "glyph", windup=0.35, recovery=0.35, cooldown=7.0,
                 damage=30, unblockable=True, radius=44, range=220, delay=1.3)
TWIN_WISP = Spell("twin_wisp", "Twin Wisps", "Two small orbs in a narrow fork; each hits a "
                  "target once.", "twin", windup=0.30, recovery=0.25, cooldown=3.2, damage=8,
                  guard_damage=16, chip=0.4, speed=280, radius=4, life=1.1)
ECHO_NECRO = Spell("echo_tome", "Echo Necromancy", "Relic spell: a spectral servant appears, "
                   "releases two orbs at the nearest foe, then fades.", "servant", windup=0.40,
                   recovery=0.30, cooldown=9.0, damage=9, radius=5, life=3.0)
SPELLS = {"bolt": ARCANE_BOLT, "glyph": RUNE_GLYPH, "frost_ring": FROST_RING,
          "starfall": STARFALL, "twin_wisp": TWIN_WISP, "echo_tome": ECHO_NECRO}

# ---------------------------------------------------------------- effect payloads
CRESCENT = Spell("crescent", "Crescent", "", "bolt", 0, 0, 0, damage=7, guard_damage=10,
                 chip=0.3, speed=300, radius=7, life=0.35)
ETHEREAL = Spell("ethereal", "Ethereal Echo", "", "bolt", 0, 0, 0, damage=10, guard_damage=14,
                 chip=0.3, speed=340, radius=9, life=0.40)
MIRROR_PULSE = Spell("mirror", "Mirror Pulse", "", "bolt", 0, 0, 0, damage=10,
                     guard_damage=16, chip=0.4, speed=330, radius=6, life=0.8)
ECHO_ORB = Spell("echo_orb", "Echo Orb", "", "bolt", 0, 0, 0, damage=8, guard_damage=12,
                 chip=0.4, speed=250, radius=5, life=1.6)
ANCHOR_BOLT = Spell("anchor_bolt", "Script Spark", "", "bolt", 0, 0, 0, damage=7,
                    guard_damage=10, chip=0.4, speed=300, radius=4, life=1.0)
AFTERSHOCK = Spell("aftershock", "Aftershock", "", "glyph", 0, 0, 0, damage=10,
                   unblockable=True, radius=24, delay=0.45)
ECHO_RING = Spell("echo_ring", "Echo Wall Circle", "", "glyph", 0, 0, 0, damage=10,
                  unblockable=True, radius=30, delay=0.35)
RESOLVE_PULSE = Spell("resolve", "Resolve Pulse", "", "glyph", 0, 0, 0, damage=10,
                      unblockable=True, radius=30, delay=0.30)
FLOW_ECHO = Spell("flow_echo", "Flow Finisher", "", "glyph", 0, 0, 0, damage=12,
                  unblockable=True, radius=26, delay=0.35)
SCRIPT_ECHO = Spell("script_echo", "Script Echo", "", "glyph", 0, 0, 0, damage=10,
                    unblockable=True, radius=26, delay=0.50)
FLOOR_PULSE = Spell("floor_pulse", "Floor Pulse", "", "glyph", 0, 0, 0, damage=16,
                    unblockable=True, radius=38, delay=1.1)

RUNES = {r["id"]: r for r in content.equipment()["workshop"]["upgrades"]}
# Runes implemented in this build (others in the data are P1 and hidden from the workshop).
IMPLEMENTED_RUNES = ("crescent_rune", "quickstep_rune", "aftershock_rune", "mirror_rune",
                     "echo_wall", "orbit_rune")
RELIC_IDS = ("bastion_shield", "echo_tome", "champion_blade")


def item_name(item_id: str) -> str:
    for it in content.equipment()["items"]:
        if it["id"] == item_id:
            return it["name"]
    for r in content.campaign()["relics"]:
        if r["id"] == item_id:
            return r["name"]
    sp = SPELLS.get(item_id)
    return sp.name if sp else item_id


def item_desc(item_id: str) -> str:
    """Player-facing description of an item, relic or spell."""
    if item_id in WEAPONS:
        return WEAPONS[item_id].desc
    if item_id in GUARD_ITEMS:
        return GUARD_ITEMS[item_id].desc
    if item_id in ROCK_ACTIONS:
        return ROCK_ACTIONS[item_id].desc
    if item_id in SPELLS:
        return SPELLS[item_id].desc
    return ""


def item_slot(item_id: str) -> str:
    if item_id in WEAPONS:
        return "weapon"
    if item_id in GUARD_ITEMS or item_id in ROCK_ACTIONS:
        return "rock"
    return "spell" if item_id in SPELLS else "?"


# Player-facing category tags. The internal slot names ("weapon", "rock") are
# engine vocabulary and were being shown to the player verbatim.
ITEM_TYPE_NAMES = {"weapon": "Armament", "rock": "Guard", "spell": "Spell"}


def item_type(item_id: str) -> str:
    """Category tag shown beside an item in menus."""
    return ITEM_TYPE_NAMES.get(item_slot(item_id), "Item")


@dataclass
class CLoadout(Loadout):
    """Runtime loadout: the V3.1 Loadout plus campaign slot ids and runes."""
    weapon_id: str = "swift"
    rock_id: str = "kite"
    spell_ids: tuple = ("bolt", "glyph")
    runes: dict = field(default_factory=dict)

    @property
    def can_guard(self) -> bool:
        return self.rock_id in GUARD_ITEMS

    @property
    def rock_action(self) -> Spell | None:
        return ROCK_ACTIONS.get(self.rock_id)

    def rune(self, item_id: str) -> str | None:
        return self.runes.get(item_id)


def build_loadout(weapon_id: str = "swift", rock_id: str = "kite",
                  spell_ids=("bolt", "glyph"), runes: dict | None = None) -> CLoadout:
    runes = dict(runes or {})
    weapon = WEAPONS.get(weapon_id, SWORD)
    if runes.get(weapon_id) == "quickstep_rune" and weapon_id in QUICK:
        weapon = QUICK[weapon_id]
    shield = GUARD_ITEMS.get(rock_id, KITE_SHIELD)
    spells = [SPELLS.get(s, ARCANE_BOLT) for s in spell_ids][:2]
    rock = ROCK_ACTIONS.get(rock_id)
    if rock is not None:
        spells.append(rock)               # hidden third index, activated by RMB
    return CLoadout(weapon=weapon, shield=shield, spells=tuple(spells), weapon_id=weapon_id,
                    rock_id=rock_id, spell_ids=tuple(spell_ids)[:2], runes=runes)
