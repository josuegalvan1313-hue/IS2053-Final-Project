"""The dungeon tile pictures used to draw map floors and walls.

A "tile sheet" is one big PNG holding many small pictures side by side. Every
picture in these sheets is 16x16 pixels, so the picture in column `col` and
row `row` starts at (col * 16, row * 16). All this module does is cut those
squares out and hand them back.

If the sheets are missing, every function returns None and the renderer falls
back to the plain coloured rectangles the game used before. A sheet that is
there but broken (not a picture, or smaller than the squares we cut from it)
counts as missing too: a square that would reach past the edge of its sheet
is never cut, so a bad file can only remove decoration, never crash the game.
"""
import hashlib
import json
import random
from pathlib import Path

import pygame

FOLDER = Path(__file__).resolve().parent / "assets" / "dungeon"
TILE = 16

# Where each picture sits on walls_floor.png, as (column, row).
FLOOR = (3, 7)                              # plain stone slabs
WALL_TOP = [(0, 2), (1, 2), (2, 2)]         # lit top surface of a wall
WALL_FACE = [(0, 3), (1, 3), (2, 3)]        # the brick side of a wall
WALL_BASE = [(0, 8), (1, 8), (2, 8)]        # brick with a shadow underneath

# Small cracks and grime, scattered over the floor so it is not perfectly flat.
DECALS = [(col, row) for row in (11, 12, 13) for col in range(7)]

# The pack is one grey dungeon, but the game has four map themes. Multiplying
# the finished picture by a colour tints the whole map without needing four
# separate tile sheets. None means "leave it grey".
# Multiplying can only darken, so these stay close to white: they lean the
# grey stone towards a colour instead of painting over it.
THEME_TINT = {
    "slate": None,
    "violet": (214, 198, 242),
    "teal": (190, 238, 230),
    "gold": (255, 232, 186),
}

_sheets: dict[str, pygame.Surface | None] = {}
_tiles: dict[tuple, pygame.Surface | None] = {}


def tile(sheet_name: str, col: int, row: int):
    """Return one 16x16 picture from a sheet, or None if it cannot be cut.

    None means the sheet is missing or broken, or this square lies outside it.
    """
    key = (sheet_name, col, row)
    if key not in _tiles:
        _tiles[key] = region(sheet_name, col * TILE, row * TILE, TILE, TILE)
    return _tiles[key]


def region(sheet_name: str, x: int, y: int, w: int, h: int):
    """Cut the w x h rectangle at (x, y) out of a sheet.

    Returns None when the sheet is missing or the rectangle does not fit
    entirely inside it, so callers simply skip that picture.
    """
    sheet = _sheet(sheet_name)
    if sheet is None or w <= 0 or h <= 0 or x < 0 or y < 0:
        return None
    sw, sh = sheet.get_size()
    if x + w > sw or y + h > sh:
        return None
    piece = pygame.Surface((w, h), pygame.SRCALPHA)
    piece.blit(sheet, (0, 0), (x, y, w, h))
    return piece


def sheet(name: str):
    """Return a whole tile sheet, or None if its file is missing."""
    return _sheet(name)


def available() -> bool:
    """True when the floor and wall sheet loaded and holds every square we use.

    The renderer only draws a tiled map when this is True; otherwise it keeps
    the plain coloured map, so a missing, broken or cut-down walls_floor.png
    can never leave holes in the floor.
    """
    if _sheet("walls_floor") is None:
        return False
    needed = [FLOOR] + WALL_TOP + WALL_FACE + WALL_BASE
    return all(tile("walls_floor", col, row) is not None for col, row in needed)


def floor():
    return tile("walls_floor", *FLOOR)


def wall(part: str, rnd: random.Random):
    """One wall picture. `part` is "top", "face" or "base"."""
    choices = {"top": WALL_TOP, "face": WALL_FACE, "base": WALL_BASE}[part]
    return tile("walls_floor", *rnd.choice(choices))


def decal(rnd: random.Random):
    """A crack or bit of grime, or None if the cracks sheet is missing.

    The random pick happens either way, so the rest of the map is laid out
    the same whether or not the cracks are there.
    """
    return tile("decorative_cracks_floor", *rnd.choice(DECALS))


def stable_seed(*parts) -> int:
    """A seed that is the same for the same parts in every run of the game.

    Python's own hash() of a string changes every time the program starts, so
    seeding with it made a map's cracks and decorations move around between
    play sessions. A blake2s digest of the parts written out as JSON does not.
    """
    text = json.dumps(parts, separators=(",", ":"), sort_keys=True, default=list)
    digest = hashlib.blake2s(text.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def reset() -> None:
    """Forget every loaded sheet, so the next call reads the files again."""
    _sheets.clear()
    _tiles.clear()


def _sheet(name: str):
    """Load a tile sheet once and remember it (None if missing or unreadable)."""
    if name not in _sheets:
        try:
            picture = pygame.image.load(str(FOLDER / f"{name}.png"))
        except (OSError, ValueError, pygame.error):
            picture = None
        if picture is not None:
            try:
                picture = picture.convert_alpha()
            except pygame.error:
                pass        # no window yet: the unconverted picture still draws
        _sheets[name] = picture
    return _sheets[name]
