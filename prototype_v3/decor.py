"""Decorations scattered around the dungeon maps.

Barrels, crates, pots and burning torches. These are pictures only: the
simulation never looks at them, so they do not block anybody and they cannot
change a fight. They exist to make a room look lived in instead of being an
empty box.

There are deliberately no chests or piles of gold among them. The only chests
on a map are the real treasure markers the player can open, so anything that
looks like loot really is loot.

Where things go is decided once per map from a seed built out of the map's
own id, size and theme, so a floor looks the same every time you walk back
into it, in every play session.
"""
import random

import pygame

from . import tileset

TILE = tileset.TILE

# Each prop is (sheet name, column, row, tiles wide, tiles tall).
# Things that lean against a wall, drawn standing on the floor below it.
# Listing a prop more than once simply makes it turn up more often.
#
# There are no ladders or staircases here on purpose. Every wall on these
# maps is a single 16px tile thick, so a four-tile ladder leaning on one
# would stick three tiles out into the open floor and look like it was
# standing up by itself. They only make sense against a wall drawn several
# tiles tall, which these maps do not have.
#
# No chests here either: a chest you cannot open would look exactly like the
# treasure chests that are real rewards.
WALL_PROPS = [
    ("Objects", 18, 0, 2, 3),    # stacked crates
    ("Objects", 18, 0, 2, 3),
    ("Objects", 18, 3, 2, 2),    # barrels and a pot
    ("Objects", 18, 3, 2, 2),
    ("Objects", 16, 0, 2, 3),    # two crates side by side
    ("Objects", 20, 2, 2, 2),    # crate, barrel and pots
]

# Small things that sit out in the open. No coins: gold on the floor that
# cannot be picked up reads as a reward the game refuses to give.
FLOOR_PROPS = [
    ("Objects", 12, 4, 1, 1),    # pot
    ("Objects", 13, 4, 1, 1),    # small pot
    ("Objects", 15, 4, 1, 1),    # clay pot
    ("Objects", 16, 4, 1, 1),    # clay pot
    ("Objects", 14, 4, 1, 1),    # little pot
    ("Objects", 17, 4, 1, 1),    # little clay pot
]

# The fire sheet is a grid: 4 kinds of fire across, 6 animation frames down.
FIRE_W, FIRE_H = 44, 48
FIRE_FRAMES = 6
FIRE_TORCH = 1          # a torch on a stick
FIRE_BRAZIER = 3        # a bowl of fire on the floor
FIRE_SPEED = 10.0       # frames per second

# How much space to leave around doors, chests, shops and other things the
# player needs to be able to see and click.
KEEP_CLEAR = 46
# No part of a decoration's picture may come closer than this to one of those
# places either, so a tall crate stack or a torch flame cannot hang over them.
PICTURE_CLEAR = 20


def build(m: dict, keep_clear_points) -> tuple[list, list]:
    """Work out where this map's decorations go.

    Returns two lists:
      props  - (picture, x, y) to paint onto the background once
      fires  - (kind, x, y) to draw every frame, because they animate
    """
    if not tileset.available():
        return [], []
    w, h = m["size"]
    rnd = random.Random(_seed(m))
    walls = [(0, 0, w, 16), (0, h - 16, w, 16), (0, 0, 16, h), (w - 16, 0, 16, h)]
    walls += [tuple(o) for o in m.get("obstacles", [])]
    protected = [tuple(pt) for pt in keep_clear_points]
    blocked = list(protected)

    props, fires = [], []

    def inside(x, y):
        return TILE <= x <= w - TILE * 2 and TILE <= y <= h - TILE * 2

    def covers(px, py, pw, ph):
        """True when a picture at (px, py), pw x ph pixels, would hide a protected place."""
        for bx, by in protected:
            if (px - PICTURE_CLEAR < bx < px + pw + PICTURE_CLEAR
                    and py - PICTURE_CLEAR < by < py + ph + PICTURE_CLEAR):
                return True
        return False

    def free(x, y):
        """True when (x, y) is clear of doors, chests, other props and walls."""
        if not inside(x, y):
            return False
        for bx, by in blocked:
            if abs(bx - x) < KEEP_CLEAR and abs(by - y) < KEEP_CLEAR:
                return False
        for wx, wy, ww, wh in walls:
            if wx - TILE < x < wx + ww and wy - TILE < y < wy + wh:
                return False
        return True

    def edge_spots(wx, wy, ww, wh):
        """The floor tiles touching a wall, with which side of it they are on.

        Nothing is placed above a wall: from this camera angle that space is
        behind the stone, so a crate put there looks like it is floating.
        """
        spots = []
        for x in range(int(wx), int(wx + ww), TILE):
            spots.append((x, wy + wh, "below"))
        for y in range(int(wy), int(wy + wh), TILE):
            spots.append((wx + ww, y, "right"))
            spots.append((wx - TILE, y, "left"))
        return spots

    def buried(px, py, pw, ph, skip):
        """True when a prop's picture would overlap stone it is not leaning on."""
        for wall in walls:
            if wall is skip:
                continue
            wx, wy, ww, wh = wall
            if (px < wx + ww and px + pw * TILE > wx
                    and py < wy + wh and py + ph * TILE > wy):
                return True
        return False

    # Clutter gathers against the walls: crates, barrels and chests.
    for wall_rect in walls:
        wx, wy, ww, wh = wall_rect
        for x, y, side in edge_spots(*wall_rect):
            if rnd.random() > 0.13 or not free(x, y):
                continue
            sheet, col, row, pw, ph = rnd.choice(WALL_PROPS)
            # Stand the prop on this tile, then shift it so it rests against
            # the wall rather than inside it.
            left = x if side != "left" else wx - pw * TILE
            top = y - (ph - 1) * TILE
            if top < 0 or left < 0 or left + pw * TILE > w:
                continue                      # would hang off the edge of the map
            # A prop below a wall is allowed to overlap that one wall: from
            # here it reads as leaning against the front of it. Overlapping
            # anything else just looks like it is sunk into the stone.
            lean_on = wall_rect if side == "below" else None
            if buried(left, top, pw, ph, lean_on) or covers(left, top, pw * TILE, ph * TILE):
                continue
            picture = _piece(sheet, col, row, pw, ph)
            if picture is None:
                continue
            props.append((picture, left, top))
            blocked.append((x, y))
            # Often drop a small pot beside it.
            if rnd.random() < 0.5:
                sx = left + (pw * TILE if rnd.random() < 0.5 else -TILE)
                if free(sx, y) and not buried(sx, y, 1, 1, lean_on):
                    sheet, col, row, sw, shh = rnd.choice(FLOOR_PROPS)
                    small = _piece(sheet, col, row, sw, shh)
                    if small is not None and not covers(sx, y - (shh - 1) * TILE,
                                                        sw * TILE, shh * TILE):
                        props.append((small, sx, y - (shh - 1) * TILE))
                        blocked.append((sx, y))

    def flame_covers(fx, fy):
        """True when a fire drawn at (fx, fy) would hang over a protected place."""
        return covers(fx - FIRE_W // 2, fy - FIRE_H + 10, FIRE_W, FIRE_H)

    # Torches mounted along the longer wall faces, spaced out to light the room.
    for wx, wy, ww, wh in walls:
        if ww >= TILE * 5:
            step = TILE * 5
            for x in range(int(wx) + step, int(wx + ww) - step // 2, step):
                y = wy + wh
                if inside(x, y) and free(x, y) and not flame_covers(x + TILE // 2, y):
                    fires.append((FIRE_TORCH, x + TILE // 2, y))
                    blocked.append((x, y))
        if wh >= TILE * 5:
            step = TILE * 5
            for y in range(int(wy) + step, int(wy + wh) - step // 2, step):
                x = wx + ww
                if inside(x, y) and free(x, y) and not flame_covers(x + TILE // 2, y):
                    fires.append((FIRE_TORCH, x + TILE // 2, y))
                    blocked.append((x, y))

    # A handful of loose pots out in the open, just enough to break up the
    # floor without making the room look like a rubbish tip.
    for _ in range(max(3, (w * h) // 90000)):
        x = rnd.randrange(TILE * 2, max(TILE * 3, w - TILE * 2), TILE)
        y = rnd.randrange(TILE * 2, max(TILE * 3, h - TILE * 2), TILE)
        if not free(x, y):
            continue
        sheet, col, row, pw, ph = rnd.choice(FLOOR_PROPS)
        picture = _piece(sheet, col, row, pw, ph)
        if picture is not None and not covers(x, y, pw * TILE, ph * TILE):
            props.append((picture, x, y))
            blocked.append((x, y))

    # One or two braziers standing out in the room itself.
    for _ in range(2):
        x = rnd.randrange(TILE * 5, max(TILE * 6, w - TILE * 5), TILE)
        y = rnd.randrange(TILE * 5, max(TILE * 6, h - TILE * 5), TILE)
        if free(x, y) and not flame_covers(x, y):
            fires.append((FIRE_BRAZIER, x, y))
            blocked.append((x, y))

    # Without a readable fire sheet there is nothing to animate. The spots
    # were still reserved above, so the crates and pots stay where they are.
    fires = [f for f in fires if fire_picture(f[0], 0.0) is not None]
    return props, fires


# Cut-out fire frames, kept so we do not rebuild the same picture every frame.
_fire_cache: dict[tuple[int, int], pygame.Surface | None] = {}


def fire_picture(kind: int, seconds: float):
    """The right animation frame of a fire for the time now."""
    frame = int(seconds * FIRE_SPEED) % FIRE_FRAMES
    key = (kind, frame)
    if key not in _fire_cache:
        # None when the sheet is missing, or too small to hold this frame.
        _fire_cache[key] = tileset.region("fire_animation", kind * FIRE_W, frame * FIRE_H,
                                          FIRE_W, FIRE_H)
    return _fire_cache[key]


def reset() -> None:
    """Forget every loaded picture, so the next map reads the files again."""
    _fire_cache.clear()
    tileset.reset()


def _piece(sheet_name, col, row, tiles_w, tiles_h):
    """Cut a prop, which may be several tiles wide and tall, out of a sheet."""
    # None when the sheet is missing or the prop would reach past its edge.
    return tileset.region(sheet_name, col * TILE, row * TILE, tiles_w * TILE, tiles_h * TILE)


def _seed(m: dict) -> int:
    """A number that is always the same for the same map, in every session."""
    return tileset.stable_seed("decor", m.get("id", ""), list(m["size"]),
                               m.get("theme", "slate"))
