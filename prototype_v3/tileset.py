"""The dungeon tile pictures used to draw map floors and walls.

A "tile sheet" is one big PNG holding many small pictures side by side. Every
picture in these sheets is 16x16 pixels, so the picture in column `col` and
row `row` starts at (col * 16, row * 16). All this module does is cut those
squares out and hand them back.

If the sheets are missing, every function returns None and the renderer falls
back to the plain coloured rectangles the game used before.
"""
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
    """Return one 16x16 picture from a sheet, or None if the sheet is missing."""
    key = (sheet_name, col, row)
    if key in _tiles:
        return _tiles[key]
    sheet = _sheet(sheet_name)
    if sheet is None:
        _tiles[key] = None
        return None
    piece = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
    piece.blit(sheet, (0, 0), (col * TILE, row * TILE, TILE, TILE))
    _tiles[key] = piece
    return piece


def sheet(name: str):
    """Return a whole tile sheet, or None if its file is missing."""
    return _sheet(name)


def available() -> bool:
    """True when the tile sheets loaded, so the renderer knows it can use them."""
    return _sheet("walls_floor") is not None


def floor():
    return tile("walls_floor", *FLOOR)


def wall(part: str, rnd: random.Random):
    """One wall picture. `part` is "top", "face" or "base"."""
    choices = {"top": WALL_TOP, "face": WALL_FACE, "base": WALL_BASE}[part]
    return tile("walls_floor", *rnd.choice(choices))


def decal(rnd: random.Random):
    return tile("decorative_cracks_floor", *rnd.choice(DECALS))


def _sheet(name: str):
    """Load a tile sheet once and remember it."""
    if name not in _sheets:
        try:
            _sheets[name] = pygame.image.load(str(FOLDER / f"{name}.png")).convert_alpha()
        except (OSError, pygame.error):
            _sheets[name] = None
    return _sheets[name]
