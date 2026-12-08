"""Display transform and native-resolution UI helpers for Prototype 0.3.

Adapted (copied, not imported) from the V2 prototype so V3 stays isolated.

The WORLD is drawn on a 640x360 surface and scaled into the window by the
largest integer factor that fits (nearest neighbour), letterboxed. All text and
UI are drawn on the native window surface with fonts sized by that factor, so
menus stay sharp at any window size.

One `Display` object is the single source of truth for:
  * world -> screen (drawing, incl. the debug overlay; includes the shake offset)
  * screen -> world (mouse aim; uses the SAME shake offset, so the world point
    under the cursor is exactly what the player sees)
  * logical UI coordinates (640x360 layout space, no shake) -> screen and back.
"""
from __future__ import annotations

import math

import pygame

from . import config as C
from .equipment import Discipline

DISCIPLINE_COLORS = {Discipline.DEFENSE: C.ROCK_COL, Discipline.MAGIC: C.PAPER_COL,
                     Discipline.WEAPON: C.SCISSORS_COL}


def dcol(d: Discipline | None):
    return DISCIPLINE_COLORS.get(d, C.TEXT_DIM)


def shade(col, f: float):
    return tuple(max(0, min(255, int(c * f))) for c in col[:3])


class Display:
    """Shared transform between window pixels, world pixels and UI layout units."""

    def __init__(self, w: int = C.WINDOW_W, h: int = C.WINDOW_H):
        self._fonts: dict[int, pygame.font.Font] = {}
        self.shake = (0.0, 0.0)          # world px
        self.resize(w, h)

    def resize(self, w: int, h: int) -> None:
        self.win_w, self.win_h = max(1, int(w)), max(1, int(h))
        s = min(self.win_w / C.LOGICAL_W, self.win_h / C.LOGICAL_H)
        self.scale = float(int(s)) if s >= 1 else s     # integer when it fits
        self.ox = (self.win_w - C.LOGICAL_W * self.scale) / 2
        self.oy = (self.win_h - C.LOGICAL_H * self.scale) / 2

    # ---- world space (with shake) ------------------------------------
    def world_to_screen(self, x: float, y: float) -> tuple[float, float]:
        return (self.ox + (x + self.shake[0]) * self.scale,
                self.oy + (y + self.shake[1]) * self.scale)

    def screen_to_world(self, mx: float, my: float) -> tuple[float, float]:
        return ((mx - self.ox) / self.scale - self.shake[0],
                (my - self.oy) / self.scale - self.shake[1])

    # ---- mouse aim ----------------------------------------------------
    AIM_RAMP_PX = 28.0        # window margin over which the extension eases in
    AIM_OVERTRAVEL = 260.0    # world px added once the cursor is hard against an edge

    @staticmethod
    def _edge_push(dist: float, ramp: float, amount: float) -> float:
        """Eased extension for a cursor `dist` window pixels from an edge."""
        if dist >= ramp:
            return 0.0
        t = (ramp - max(0.0, dist)) / ramp
        return amount * t * t

    def aim_point(self, mx: float, my: float) -> tuple[float, float]:
        """Cursor in world space, extended past any window edge it is pinned to.

        The canvas is letterboxed by an INTEGER scale, so at window sizes that
        are exact multiples of it (1280x720, 1920x1080, 2560x1440) there is no
        letterbox and the cursor stops at the canvas edge. The arena floor sits
        16 px above that edge, so a fighter standing on the floor can only be
        aimed about 6 degrees downward -- while AI fighters, which aim in world
        coordinates, turn freely. Extending the aim point past a pinned edge
        restores the full angular range. The ramp keeps it continuous, and a
        cursor more than AIM_RAMP_PX from every edge is untouched.
        """
        wx, wy = self.screen_to_world(mx, my)
        ramp, amt = self.AIM_RAMP_PX, self.AIM_OVERTRAVEL
        wx -= self._edge_push(mx, ramp, amt)
        wx += self._edge_push(self.win_w - 1 - mx, ramp, amt)
        wy -= self._edge_push(my, ramp, amt)
        wy += self._edge_push(self.win_h - 1 - my, ramp, amt)
        return wx, wy

    # ---- UI layout space (no shake) -----------------------------------
    def ui(self, x: float, y: float) -> tuple[int, int]:
        return int(round(self.ox + x * self.scale)), int(round(self.oy + y * self.scale))

    def ui_rect(self, x, y, w, h) -> pygame.Rect:
        x0, y0 = self.ui(x, y)
        x1, y1 = self.ui(x + w, y + h)
        return pygame.Rect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))

    def screen_to_ui(self, mx: float, my: float) -> tuple[float, float]:
        return (mx - self.ox) / self.scale, (my - self.oy) / self.scale

    def px(self, v: float) -> int:
        return max(1, int(round(v * self.scale)))

    def font(self, size: float) -> pygame.font.Font:
        """`size` is a line height in layout units; rendered at native resolution."""
        px = max(9, int(round(size * self.scale * 1.45)))
        f = self._fonts.get(px)
        if f is None:
            f = pygame.font.Font(None, px)
            self._fonts[px] = f
        return f


class UI:
    """Immediate-mode helpers drawing on the native window surface."""

    def __init__(self, surface: pygame.Surface, disp: Display):
        self.s = surface
        self.d = disp
        self.buttons: list[tuple[pygame.Rect, object, bool]] = []   # rebuilt every frame
        self.mouse = (0, 0)

    def begin(self, surface: pygame.Surface, mouse) -> None:
        self.s = surface
        self.buttons = []
        self.mouse = mouse

    # ---- primitives (layout units) -------------------------------------
    def text(self, txt, x, y, size=8, color=C.TEXT, align="left", shadow=True, valign="top"):
        f = self.d.font(size)
        img = f.render(str(txt), True, color)
        sx, sy = self.d.ui(x, y)
        if align == "center":
            sx -= img.get_width() // 2
        elif align == "right":
            sx -= img.get_width()
        if valign == "middle":
            sy -= img.get_height() // 2
        if shadow:
            sh = f.render(str(txt), True, (8, 10, 14))
            o = max(1, int(self.d.scale // 2))
            self.s.blit(sh, (sx + o, sy + o))
        self.s.blit(img, (sx, sy))
        return img.get_width() / self.d.scale

    def text_at(self, txt, sx, sy, size=8, color=C.TEXT, center=True, alpha=255):
        """Text at a SCREEN position (used for world-anchored labels)."""
        f = self.d.font(size)
        img = f.render(str(txt), True, color)
        sh = f.render(str(txt), True, (8, 10, 14))
        if alpha < 255:
            img.set_alpha(alpha)
            sh.set_alpha(alpha)
        x = sx - img.get_width() // 2 if center else sx
        y = sy - img.get_height() // 2
        o = max(1, int(self.d.scale // 2))
        self.s.blit(sh, (x + o, y + o))
        self.s.blit(img, (x, y))

    def width(self, txt, size=8) -> float:
        return self.d.font(size).size(str(txt))[0] / self.d.scale

    def wrap(self, txt, width, size=8) -> list[str]:
        words, lines, cur = str(txt).split(), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if self.width(trial, size) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def para(self, txt, x, y, width, size=7, color=C.TEXT_DIM, line=None) -> float:
        line = line or size * 1.25
        for ln in self.wrap(txt, width, size):
            self.text(ln, x, y, size, color, shadow=False)
            y += line
        return y

    def rect(self, x, y, w, h, color, alpha=None, border=0, radius=0):
        r = self.d.ui_rect(x, y, w, h)
        rad = self.d.px(radius) if radius else 0
        if alpha is not None:
            surf = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(surf, (*color[:3], alpha), surf.get_rect(), border, border_radius=rad)
            self.s.blit(surf, r.topleft)
        else:
            pygame.draw.rect(self.s, color, r, self.d.px(border) if border else 0, border_radius=rad)
        return r

    def panel(self, x, y, w, h, accent=C.WALL_COL, alpha=235, fill=(26, 30, 41)):
        self.rect(x, y, w, h, fill, alpha=alpha, radius=3)
        self.rect(x, y, w, h, accent, border=1, radius=3)

    def bar(self, x, y, w, h, frac, col, back=(18, 21, 29), border=C.WALL_TOP):
        self.rect(x, y, w, h, back)
        if frac > 0:
            self.rect(x, y, max(0.5, w * min(1.0, frac)), h, col)
        self.rect(x, y, w, h, border, border=0.5 if self.d.scale >= 2 else 1)

    def dim(self, alpha=170):
        ov = pygame.Surface(self.s.get_size(), pygame.SRCALPHA)
        ov.fill((8, 10, 16, alpha))
        self.s.blit(ov, (0, 0))

    def hovered(self, x, y, w, h) -> bool:
        return self.d.ui_rect(x, y, w, h).collidepoint(self.mouse)

    def button(self, x, y, w, h, label, action=None, enabled=True, size=8, accent=C.GOLD,
               selected=False):
        hot = enabled and (self.hovered(x, y, w, h) or selected)
        fill = (52, 60, 80) if hot else (34, 40, 54) if enabled else (26, 29, 37)
        self.rect(x, y, w, h, fill, radius=2)
        self.rect(x, y, w, h, accent if hot else (C.WALL_COL if enabled else (50, 55, 66)),
                  border=1, radius=2)
        self.text(label, x + w / 2, y + h / 2, size, C.TEXT if enabled else (100, 106, 118),
                  align="center", valign="middle", shadow=False)
        r = self.d.ui_rect(x, y, w, h)
        self.buttons.append((r, action, enabled))
        return hot

    def click(self, pos) -> object | None:
        """Return the action of the enabled button under `pos` (last frame's layout)."""
        for r, action, enabled in reversed(self.buttons):
            if r.collidepoint(pos):
                return action if enabled else None
        return None

    def sprite(self, picture, x, y, size):
        """Draw a square picture with its top-left corner at layout (x, y).

        `size` is how wide and tall it should be in layout units. Pixel art is
        resized with plain scaling so the pixels stay sharp and square.
        """
        side = max(1, self.d.px(size))
        if picture.get_size() != (side, side):
            picture = pygame.transform.scale(picture, (side, side))
        self.s.blit(picture, self.d.ui(x, y))

    def glyph(self, discipline, x, y, size, color=None):
        """Discipline glyph centred at layout (x, y), `size` layout units radius."""
        sx, sy = self.d.ui(x, y)
        draw_glyph(self.s, discipline, sx, sy, size * self.d.scale, color)


def draw_glyph(surf, discipline, cx, cy, size, color=None, outline=True):
    """Rock hexagon (defense), Paper folded diamond (magic), Scissors crossed blades (weapons)."""
    col = color or dcol(discipline)
    dark = shade(col, 0.45)
    lw = max(1, int(size / 6))
    if discipline is Discipline.DEFENSE:
        pts = [(cx + size * math.cos(math.pi / 6 + k * math.pi / 3),
                cy + size * math.sin(math.pi / 6 + k * math.pi / 3)) for k in range(6)]
        pygame.draw.polygon(surf, col, pts)
        if outline:
            pygame.draw.polygon(surf, dark, pts, lw)
    elif discipline is Discipline.MAGIC:
        pts = [(cx, cy - size), (cx + size * 0.75, cy), (cx, cy + size), (cx - size * 0.75, cy)]
        pygame.draw.polygon(surf, col, pts)
        pygame.draw.polygon(surf, shade(col, 1.25), [pts[0], pts[1], (cx, cy)])
        if outline:
            pygame.draw.polygon(surf, dark, pts, lw)
        pygame.draw.line(surf, dark, pts[3], pts[1], lw)
    elif discipline is Discipline.WEAPON:
        w = max(2, int(size / 3))
        pygame.draw.line(surf, col, (cx - size, cy - size * 0.8), (cx + size, cy + size * 0.8), w)
        pygame.draw.line(surf, col, (cx - size, cy + size * 0.8), (cx + size, cy - size * 0.8), w)
        r = max(2, w)
        pygame.draw.circle(surf, col, (int(cx - size), int(cy - size * 0.8)), r, max(1, r // 2))
        pygame.draw.circle(surf, col, (int(cx - size), int(cy + size * 0.8)), r, max(1, r // 2))
    else:
        pygame.draw.circle(surf, col, (int(cx), int(cy)), max(2, int(size)), max(1, int(size / 4)))
