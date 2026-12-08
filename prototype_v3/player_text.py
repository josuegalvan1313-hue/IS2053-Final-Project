"""Player-facing text (PKG-004).

The final copy lives in content/player_text.json, built from the PKG-004
package (items.final.json and ui.final.json) with the developer notes taken
out. This module only looks strings up and formats them; it changes no
mechanics. Numbers that come from the runtime (damage, cooldowns, delays,
prices) are generated from the live gear objects, so the text follows the
game if a value ever changes. tests/test_text_v4.py checks that the generated
numbers still equal the final copy.
"""
from __future__ import annotations

from . import config as C
from . import content, gear


def data() -> dict:
    return content._load("player_text")


def t(key: str, /, **kw) -> str:
    """A UI string by dotted key, e.g. t("pause.resume") or t("hud.rank", rank=1)."""
    node = data()
    for part in key.split("."):
        node = node[part]
    return node.format(**kw) if kw else node


def num(x: float) -> str:
    """2.4 -> '2.4', 5.0 -> '5', 0.85 -> '0.85'."""
    return f"{x:g}"


def short_name(item_id: str) -> str:
    """Compact name for the HUD only; menus use the full item name."""
    return data()["hud"]["short_names"].get(item_id, gear.item_name(item_id))


def encounter_name(enc: dict) -> str:
    """Display name of an encounter (display-only alias; ids and data are unchanged)."""
    return data()["encounter_names"].get(enc.get("id", ""), enc.get("name", ""))


def phase_title(boss_id: str, fallback: str = "") -> str:
    return data()["guardian_phase_titles"].get(boss_id, fallback)


# ---------------------------------------------------------------- stats from runtime
def _weapon_stats(item_id: str, weapon) -> str:
    dmg = " / ".join(num(s.damage) for s in weapon.stages)
    out = f"{len(weapon.stages)}-hit combo · {dmg} damage"
    if item_id == "heavy":
        out += " · Guard damage " + " / ".join(num(s.guard_damage) for s in weapon.stages)
    if item_id == "champion_blade" and weapon is gear.ILYAN_EDGE:
        out += f" · Echo: {num(gear.ETHEREAL.damage)} damage"
    return out


def runtime_stats(key: str) -> str | None:
    """Compact stats generated from the live objects, or None where the copy is
    descriptive rather than numeric. Keys: item ids, 'item:rune' variants, rune ids."""
    if key in ("swift:quickstep_rune", "spear:quickstep_rune"):
        iid = key.split(":")[0]
        return _weapon_stats(iid, gear.QUICK[iid])
    if key in gear.WEAPONS:
        return _weapon_stats(key, gear.WEAPONS[key])
    if key == "kite":
        return f"Parry window: {num(C.PARRY_WINDOW)} s · Chip = damage through guard"
    if key == "bastion_shield":
        from .world import WARD_TIME
        return f"Normal shield · Ward lasts up to {num(WARD_TIME)} s"
    if key == "wall":
        w = gear.WALL
        return f"{num(w.life)} s duration · {num(w.cooldown)} s cooldown"
    sl = gear.SLING
    if key == "sling":
        return (f"{num(sl.damage)} damage · {num(sl.guard_damage)} guard damage · "
                f"{num(sl.cooldown)} s cooldown")
    if key == "sling:orbit_rune":
        return (f"{num(sl.damage)} damage per stone · {num(sl.guard_damage)} guard damage "
                f"per stone · {num(sl.cooldown)} s cooldown")
    if key == "bolt":
        b = gear.SPELLS["bolt"]
        return (f"{num(b.damage)} damage · {num(b.guard_damage)} guard damage · "
                f"{round(b.chip * 100)}% through guard · {num(b.cooldown)} s cooldown")
    if key in ("glyph", "frost_ring", "starfall"):
        s = gear.SPELLS[key]
        return (f"{num(s.damage)} damage per foe · {num(s.delay)} s delay · "
                f"{num(s.cooldown)} s cooldown")
    if key == "twin_wisp":
        s = gear.TWIN_WISP
        return (f"{num(s.damage)} damage per orb · {num(s.guard_damage)} guard damage per orb"
                f" · {num(s.cooldown)} s cooldown")
    if key == "echo_tome":
        s = gear.ECHO_NECRO
        # the orbs the echo fires carry the ECHO_ORB payload, not the summon's own figure
        return (f"{num(gear.ECHO_ORB.damage)} damage per orb · {num(s.cooldown)} s cooldown · "
                f"Up to {num(s.life)} s duration")
    if key == "tonic":
        from .game import MAX_TONICS_PER_MAP
        words = {1: "One", 2: "Two", 3: "Three"}
        price = content.campaign()["shop"]["heal_price"]
        return f"{price} gold · {words.get(MAX_TONICS_PER_MAP, MAX_TONICS_PER_MAP)} purchases per area"
    if key == "rest":
        return f"{content.campaign()['shop']['rest_price']} gold · Once per area"
    if key == "crescent_rune":
        return f"{num(gear.CRESCENT.damage)} bonus projectile damage if it hits"
    if key == "aftershock_rune":
        return f"{num(gear.AFTERSHOCK.damage)} damage per foe · {num(gear.AFTERSHOCK.delay)} s delay"
    if key == "mirror_rune":
        return f"{num(gear.MIRROR_PULSE.damage)} pulse damage if it hits"
    if key == "echo_wall":
        return f"{num(gear.ECHO_RING.damage)} damage per foe · {num(gear.ECHO_RING.delay)} s delay"
    if key == "orbit_rune":
        return f"{num(sl.damage)} damage per stone · {num(sl.cooldown)} s cooldown"
    return None


# ---------------------------------------------------------------- item text
def variant_key(item_id: str, rune: str | None) -> str | None:
    """The variant entry that replaces the base text when this rune is installed."""
    key = f"{item_id}:{rune}" if rune else None
    return key if key in data()["variants"] else None


def item_text(item_id: str, rune: str | None = None) -> dict:
    """{'category', 'description', 'stats', 'rune'} for an item, spell, relic or service.

    `rune` is the rune installed on the item (owned items resolve it even when
    unequipped). A rune that changes the moveset uses its variant text; any
    other installed rune is described after the item, with its name."""
    d = data()
    vk = variant_key(item_id, rune)
    src = d["variants"][vk] if vk else d["items"].get(item_id)
    if src is None:
        return dict(category=gear.item_type(item_id), description=gear.item_desc(item_id),
                    stats="", rune="", glossary=[])
    stats = runtime_stats(vk or item_id) or src.get("stats", "")
    rune_line = ""
    if rune and rune in d["runes"]:
        r = d["runes"][rune]
        rune_line = t("inventory.rune", name=gear.RUNES[rune]["name"]) + "."
        if not vk:          # a variant's own text already describes the new moveset
            rune_line += f" {r['description']} ({runtime_stats(rune) or r['stats']})"
    return dict(category=src["category"], description=src["description"], stats=stats,
                rune=rune_line, glossary=[d["glossary"][g] for g in GLOSSARY_FOR.get(item_id, ())])


# Glossary terms explained in an item's details (no separate glossary screen).
GLOSSARY_FOR = {"kite": ("guard", "chip"), "bastion_shield": ("ward",),
                "glyph": ("unblockable",), "frost_ring": ("unblockable",),
                "starfall": ("unblockable",), "heavy": ("windup",)}


def category(item_id: str) -> str:
    """Display category: Weapon, Shield, Rock tool, Spell, Relic weapon, ..."""
    it = data()["items"].get(item_id)
    return it["category"] if it else gear.item_type(item_id)


def rune_text(rune_id: str) -> dict:
    """{'description', 'stats', 'eligible'} for a workshop rune."""
    r = data()["runes"][rune_id]
    eligible = ", ".join(gear.item_name(i) for i in gear.RUNES[rune_id]["eligible"])
    return dict(description=r["description"], stats=runtime_stats(rune_id) or r["stats"],
                eligible=eligible)
