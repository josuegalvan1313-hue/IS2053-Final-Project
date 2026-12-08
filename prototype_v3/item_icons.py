"""Pictures for the game's items.

Every item can have one small PNG picture (16x16). The same picture is used
in two places: as an icon in the shop and inventory lists, and as the weapon
the player holds in the arena.

If an item has no picture yet, the functions here return None and the game
falls back to the shapes it has always drawn. Nothing breaks.
"""
import math
from pathlib import Path

import pygame

FOLDER = Path(__file__).resolve().parent / "assets" / "items"

# Which picture file belongs to which item. Add a line here when new art
# arrives. The names on the left are the item ids used everywhere else in
# the game (see content/equipment.json).
ITEM_FILES = {
    "swift": "item4.png",       # Wayfarer's Sword
    "spear": "item175.png",     # Astral Spear
    "heavy": "item62.png",      # Granite Hammer
    "kite": "item200.png",      # Kite Shield
    "wall": "item204.png",      # Boulder Wall
    "tonic": "item422.png",     # Healing Tonic (consumable)
}

# The artwork is drawn diagonally, pointing up and to the right. Angles in
# this game are measured in the usual screen way: 0 points straight right,
# and the angle grows clockwise because y grows downward. "Up and to the
# right" is therefore -45 degrees.
ART_ANGLE = -45

# Pictures we have already loaded, so each file is read from disk only once.
# The value is a Surface, or None when that item has no picture.
_loaded: dict[str, pygame.Surface | None] = {}


def icon(item_id: str):
    """Return the 16x16 picture for an item, or None if we have none.

    This is the picture exactly as the artist drew it. Use it for shop rows,
    inventory rows, and anywhere the item is shown sitting still.
    """
    if item_id not in _loaded:
        _loaded[item_id] = _load_from_disk(item_id)
    return _loaded[item_id]


def held(item_id: str, aim_radians: float):
    """Return the item's picture turned to point in the direction of aim.

    `aim_radians` is the direction the fighter is facing or swinging, the
    same number the rest of the game uses.
    """
    picture = icon(item_id)
    if picture is None:
        return None
    # How far the picture has to turn, clockwise, to go from the direction it
    # was drawn in to the direction we are aiming.
    turn = math.degrees(aim_radians) - ART_ANGLE
    # pygame.transform.rotate turns counter-clockwise, so we give it -turn.
    return pygame.transform.rotate(picture, -turn)


def _load_from_disk(item_id: str):
    """Read one item's PNG file. Returns None if there is no file for it."""
    file_name = ITEM_FILES.get(item_id)
    if file_name is None:
        return None                     # this item has no art yet
    try:
        return pygame.image.load(str(FOLDER / file_name)).convert_alpha()
    except (OSError, pygame.error):
        return None                     # missing or unreadable: use fallback art
