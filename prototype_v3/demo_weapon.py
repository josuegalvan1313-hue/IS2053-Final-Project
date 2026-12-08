"""Optional, deliberately overpowered presentation weapon; never enabled by the normal launcher.

Run python -m prototype_v3.demo_weapon --check for a non-graphical loadout check.
Run python -m prototype_v3.demo_weapon for the clearly labelled demo campaign.
"""
from __future__ import annotations

import os
import sys

from . import content, game, gear, player_text
from .equipment import Stage, Weapon, WEAPON_BY_NAME

ID = "demo_blade"
NAME = "Demonstration Blade"
DAMAGE = 90
DEMO_WEAPON = Weapon(
    ID, NAME,
    "Demo only: a fast, very wide swing with 90 damage and high guard damage.",
    (Stage("Demo sweep", 0.09, 0.12, 0.14, 0.0, DAMAGE, 200, 145, 155,
           knockback=35, armor=45, hitstun=0.25, whiff_recovery=0.04, track=12.0),),
)


def enable() -> None:
    """Register the separate weapon in this process only, not the source data."""
    gear.WEAPONS[ID] = DEMO_WEAPON
    WEAPON_BY_NAME[NAME] = DEMO_WEAPON
    catalogue = content.equipment()["items"]
    if not any(it["id"] == ID for it in catalogue):
        catalogue.append(dict(id=ID, name=NAME, slot="weapon", price=0, available_act=0))
    start = content.campaign()["start"]
    if ID not in start["owned_items"]:
        start["owned_items"].append(ID)
    start["weapon"] = ID
    player_text.data()["items"][ID] = {
        "category": "Demo weapon", "description": DEMO_WEAPON.desc,
        "stats": "1-hit combo · 90 damage",
    }
    player_text.data()["hud"]["short_names"][ID] = "Demo Blade"


def check() -> None:
    enable()
    enable()  # registration is idempotent
    for route in game.ROUTES:
        state = game.GameState.new(route, seed=1)
        game.validate(state)
        assert state.owned.count(ID) == 1
        assert state.equipped["weapon"] == ID
        assert state.loadout().weapon is DEMO_WEAPON
        assert state.loadout().weapon.stages[0].damage == DAMAGE
        assert gear.item_name(ID) == NAME
        assert player_text.item_text(ID)["stats"] == "1-hit combo · 90 damage"
        assert gear.WEAPONS["swift"] is gear.SWORD
    print("Demo loadout checks passed for all four routes (not a combat playtest).")


def main() -> int:
    args = sys.argv[1:]
    if args == ["--check"]:
        check()
        return 0
    if "--arena" in args or "--autoplay" in args:
        print("Demo Blade is for the campaign. Use the normal launcher for arena mode.")
        return 2
    # Never read or overwrite the ordinary campaign save or settings.
    os.environ["CROWN_SAVE_DIR"] = str(game.data_dir() / "demo-weapon")
    enable()
    from . import item_icons
    item_icons.ITEM_FILES[ID] = item_icons.ITEM_FILES["swift"]
    from .campaign_app import CampaignApp
    from . import campaign_app
    # Label the actual window so the demonstration cannot be mistaken for normal balance.
    class DemoApp(CampaignApp):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.pg.display.set_caption("Crown of the Three Hands — DEMO WEAPON MODE")
    campaign_app.CampaignApp = DemoApp
    print("DEMO WEAPON MODE — 90 damage per landed hit; normal saves untouched.")
    return campaign_app.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
