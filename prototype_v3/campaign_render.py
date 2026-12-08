"""Campaign world renderer (V1): scrolling maps, sprites, markers and campaign effects.

Extends the V3.1 WorldRenderer (same feedback, telegraphs, weapon arcs and
labels). The whole map is drawn on a map-sized canvas; the app blits the
640x360 camera window from it. The Display's world offset includes the camera,
so labels and mouse aim use the same transform as the picture.
Sprites are decorative only: hitboxes stay the simulation's circles (F3).
"""
from __future__ import annotations

import math
import random

import pygame

from . import config as C
from . import content
from . import decor
from . import tileset
from .player_text import phase_title
from .render import F, WorldRenderer, team_col
from .ui import shade

THEMES = {"slate": ((0x28, 0x2F, 0x3D), (0x56, 0x62, 0x76)),
          "violet": ((0x2E, 0x26, 0x3E), (0x5E, 0x4E, 0x7A)),
          "teal": ((0x1F, 0x34, 0x36), (0x3E, 0x6E, 0x6C)),
          "gold": ((0x36, 0x2E, 0x22), (0x7A, 0x66, 0x40))}
HUT_COLS = {"store": (0xE8, 0xBD, 0x72), "workshop": (0xF0, 0x8A, 0x4A),
            "library": (0x9C, 0xB8, 0xF0)}
SPRITE_SIZE = {"actors/bastion": 72, "actors/necromancer": 40, "actors/ilyan": 36}


class CampaignRenderer(WorldRenderer):
    def __init__(self, assets, seed: int = 0):
        super().__init__(seed)
        self.assets = assets
        self.bg = None
        self.bg_key = None
        self.fires = []           # animated torches for the current map
        self.ov = None
        self._cur = None
        self.enemy_sprites = assets.manifest.get("enemy_sprites", {}) if assets else {}

    # ------------------------------------------------------------ background
    def background(self, m: dict) -> pygame.Surface:
        key = (m["id"], tuple(m["size"]))
        if self.bg_key == key:
            return self.bg
        w, h = m["size"]
        theme = m.get("theme", "slate")
        rects = [(0, 0, w, 16), (0, h - 16, w, 16), (0, 0, 16, h), (w - 16, 0, 16, h)]
        rects += [tuple(o) for o in m.get("obstacles", [])]
        if tileset.available():
            bg = self._dungeon_background(w, h, theme, rects, m.get("id", ""))
            props, self.fires = decor.build(m, self._keep_clear(m))
            for picture, px, py in props:
                bg.blit(picture, (px, py))
        else:
            bg = self._plain_background(w, h, theme, rects)
            self.fires = []
        self.bg, self.bg_key = bg, key
        self.ov = pygame.Surface((w, h), pygame.SRCALPHA)
        self.fxs = pygame.Surface((w, h), pygame.SRCALPHA)
        return bg

    def _keep_clear(self, m: dict) -> list:
        """Places a decoration must not cover: doors, chests, shops, NPCs.

        These are the same positions draw_campaign uses for each marker, so a
        crate can never be painted over something the player has to find.
        """
        points = [tuple(m["exit"])]
        points.append((m["exit"][0], m["exit"][1] + 12))        # portal picture
        points += [tuple(t["position"]) for t in m.get("treasures", [])]
        points += [tuple(hut["position"]) for hut in m.get("huts", [])]
        points += [tuple(m.get("spawn", (0, 0)))]
        for enc in m.get("encounters", []):
            x, y, zw, zh = enc["zone"]
            points.append((x + zw / 2, y + zh / 2))
        hub = content.campaign()["hub"]
        if m.get("id") == hub.get("id"):
            ax, ay = hub["archivist"]
            points.append((ax, ay))                              # the Archivist
            points.append((ax + 90, ay - 140))                   # training circle
        if m.get("kind") == "divine":
            from .campaign import WARDEN_POS
            points.append(tuple(WARDEN_POS))                     # the Warden
            points.append((m["size"][0] - 120, m["size"][1] // 2 + 8))   # the crown
        return points

    def _dungeon_background(self, w, h, theme, rects, map_id="") -> pygame.Surface:
        """Draw the map out of 16x16 dungeon tiles.

        The floor is laid down first across the whole map, then a few cracks
        are sprinkled on it, then every wall rectangle is drawn on top. A wall
        is drawn in three parts so it looks solid: its first row is the lit
        top surface, its last row is brick with a shadow, and anything between
        is plain brick. The cracks are optional: if their sheet is missing the
        floor is simply left clean.
        """
        bg = pygame.Surface((w, h))
        # The same seed every time, so a map looks identical each time you
        # enter it instead of shuffling its cracks around. tileset.stable_seed
        # does not change between runs the way Python's hash() of a string does.
        rnd = random.Random(tileset.stable_seed("floor", map_id, w, h, theme))
        floor = tileset.floor()
        for y in range(0, h, tileset.TILE):
            for x in range(0, w, tileset.TILE):
                bg.blit(floor, (x, y))
        for _ in range((w * h) // 9000):
            x = rnd.randrange(max(1, w // tileset.TILE)) * tileset.TILE
            y = rnd.randrange(max(1, h // tileset.TILE)) * tileset.TILE
            crack = tileset.decal(rnd)
            if crack is not None:
                bg.blit(crack, (x, y))
        for x0, y0, rw, rh in rects:
            rows = max(1, int(rh) // tileset.TILE)
            for ry in range(rows):
                if rows == 1 or ry == rows - 1:
                    part = "base"
                elif ry == 0:
                    part = "top"
                else:
                    part = "face"
                for x in range(int(x0), int(x0 + rw), tileset.TILE):
                    piece = tileset.wall(part, rnd)
                    if piece is None:
                        continue
                    y = int(y0) + ry * tileset.TILE
                    bg.blit(piece, (x, y), (0, 0, min(tileset.TILE, x0 + rw - x),
                                            min(tileset.TILE, y0 + rh - y)))
        tint = tileset.THEME_TINT.get(theme)
        if tint is not None:
            shade_layer = pygame.Surface((w, h))
            shade_layer.fill(tint)
            bg.blit(shade_layer, (0, 0), special_flags=pygame.BLEND_MULT)
        return bg

    def _plain_background(self, w, h, theme, rects) -> pygame.Surface:
        """The original coloured-rectangle map, used when the tiles are missing."""
        floor, wall = THEMES.get(theme, THEMES["slate"])
        bg = pygame.Surface((w, h))
        bg.fill(floor)
        tile = self.assets.image(f"tiles/{theme}_floor", (32, 32)) if self.assets else None
        wtile = self.assets.image(f"tiles/{theme}_wall", (16, 16)) if self.assets else None
        for ty in range(0, h, 32):
            for tx in range(0, w, 32):
                if tile is not None:
                    bg.blit(tile, (tx, ty))
                else:
                    col = floor if ((tx + ty) // 32) % 2 == 0 else shade(floor, 1.12)
                    pygame.draw.rect(bg, col, (tx, ty, 32, 32))
        for r in rects:
            x, y, rw, rh = r
            if wtile is not None:
                for ty in range(int(y), int(y + rh), 16):
                    for tx in range(int(x), int(x + rw), 16):
                        bg.blit(wtile, (tx, ty), (0, 0, min(16, x + rw - tx), min(16, y + rh - ty)))
            else:
                pygame.draw.rect(bg, wall, r)
            pygame.draw.rect(bg, shade(wall, 1.3), r, 1)
        return bg

    def _sprite(self, key, size):
        return self.assets.image(key, size) if self.assets else None

    # ------------------------------------------------------------ main draw
    def draw_campaign(self, surf: pygame.Surface, camp, cam) -> None:
        m = camp.map
        w = camp.world
        surf.blit(self.background(m), (0, 0))
        # Burning torches and braziers. They are drawn every frame because
        # they animate; self.time is the clock the renderer already keeps.
        for kind, fx, fy in self.fires:
            picture = decor.fire_picture(kind, self.time)
            if picture is not None:
                surf.blit(picture, (fx - decor.FIRE_W // 2,
                                    fy - decor.FIRE_H + 10))
        s = camp.state
        ov = self.ov
        ov.fill((0, 0, 0, 0))
        # encounter zones
        for enc in m.get("encounters", []):
            if enc["id"] in s.cleared:
                continue
            x, y, zw, zh = enc["zone"]
            active = camp.encounter is enc
            col = (255, 90, 90, 200) if active else (255, 170, 90, 70 if not enc.get("required")
                                                     else 110)
            pygame.draw.rect(ov, col, (x, y, zw, zh), 2 if active else 1)
        if camp.state.floor < 0:
            ax, ay = content.campaign()["hub"]["archivist"]
            pygame.draw.circle(ov, (*C.GOLD, 60), (ax + 90, ay - 140), 46, 2)   # training circle
        # treasures, exit, huts, NPCs
        for t in m.get("treasures", []):
            if t["id"] in s.claimed:
                continue
            self._prop(surf, "props/chest", t["position"], 24, (0xC8, 0x96, 0x4A))
        ex, ey = m["exit"]
        locked = any(e.get("required") and e["id"] not in s.cleared for e in m.get("encounters", []))
        if m.get("kind") != "divine":
            pygame.draw.circle(ov, ((120, 120, 140, 120) if locked else (*C.GOLD, 140)),
                               (ex, ey), 22, 2)
            self._prop(surf, "props/portal", (ex, ey + 12), 32, C.GOLD)
        else:
            self._prop(surf, "props/crown", (m["size"][0] - 120, m["size"][1] // 2 + 8), 32, C.GOLD)
        for hut in m.get("huts", []):
            hx, hy = hut["position"]
            pygame.draw.ellipse(ov, (0, 0, 0, 90), (hx - 16, hy - 4, 32, 10))
            self._prop(surf, hut.get("marker", ""), (hx, hy + 6), 32, HUT_COLS.get(hut["type"]))
        if camp.state.floor < 0:
            self._prop(surf, "actors/archivist", (ax, ay + 8), 32, C.TEXT)
        if m.get("kind") == "divine":
            from .campaign import WARDEN_POS
            self._prop(surf, "actors/warden", (WARDEN_POS[0], WARDEN_POS[1] + 8), 32, C.TEXT)
        # campaign effects (ground layer)
        for b in w.barriers:
            r = b.rect
            frac = max(0.0, min(1.0, b.life / 3.0))
            pygame.draw.rect(surf, shade(C.ROCK_COL, 0.6 + 0.4 * frac), (r.x, r.y, r.w, r.h))
            pygame.draw.rect(surf, team_col(b.team), (r.x, r.y, r.w, r.h), 1)
        for a in w.anchors:
            pygame.draw.circle(ov, (*C.PAPER_COL, 160), (int(a.x), int(a.y)), 7, 2)
        if len(w.anchors) >= 2:
            a0, a1 = w.anchors[0], w.anchors[1]
            pygame.draw.line(ov, (*C.PAPER_COL, 140), (a0.x, a0.y), (a1.x, a1.y), 1)
        for g in w.glyphs:
            self._draw_glyph(ov, g)
        for f in w.fighters:
            pygame.draw.ellipse(ov, (0, 0, 0, 90), (f.x - f.collider, f.y - 3, f.collider * 2, 6))
            if f.exposed:
                self._dashed_ring(ov, f.x, f.y, 13, (*C.OPEN_COL, 230), self.time * 3)
            if getattr(f, "ward", 0) > 0:
                pygame.draw.circle(ov, (180, 230, 255, 170), (int(f.x), int(f.y - 10)),
                                   int(f.hurt + 10), 2)
        for sv in w.servants:
            col = (170, 120, 230) if sv.kind == "echo" else (140, 230, 200)
            tell = sv.tell > 0
            alpha = 90 if tell else 200
            pygame.draw.circle(ov, (*col, alpha), (int(sv.x), int(sv.y - 8)), 7 if tell else 9)
            pygame.draw.circle(ov, (*col, 230), (int(sv.x), int(sv.y - 8)), 12, 1)
            if tell:
                pygame.draw.circle(ov, (255, 90, 90, 160), (int(sv.x), int(sv.y - 8)),
                                   int(4 + 10 * (1 - sv.tell / 0.9)), 1)
        for a in self.afterimages:
            self._figure_plain(ov, a[0], a[1], (*team_col(a[2]), int(150 * a[3] / 0.22)))
        for fl in self.flashes:
            frac = fl[4] / fl[5]
            pygame.draw.circle(ov, (*fl[3], int(200 * frac)), (int(fl[0]), int(fl[1])),
                               int(fl[2] * (1.2 - 0.4 * frac)), 2)
        surf.blit(ov, (0, 0))
        fx = self.fxs
        fx.fill((0, 0, 0, 0))
        for f in sorted(w.fighters, key=lambda f: f.y):
            self._cur = f
            self._fighter(surf, fx, f, w)
            self._cur = None
        surf.blit(fx, (0, 0))
        for b in w.bolts:
            self._bolt(surf, b)
        for p in self.particles:
            a = max(0.0, p.life / p.max)
            pygame.draw.circle(surf, shade(p.col, 0.5 + 0.5 * a), (int(p.x), int(p.y)),
                               max(1, int(p.size * (0.5 + a))))

    def _prop(self, surf, key, pos, size, col):
        img = self._sprite(key, (size, size))
        x, y = pos
        if img is not None:
            surf.blit(img, (int(x - size / 2), int(y - size)))
        else:
            pygame.draw.rect(surf, col or C.TEXT, (x - size / 3, y - size * 0.7, size * 0.66,
                                                   size * 0.66), 0, 3)

    def sprite_key(self, f) -> str:
        if f.team == 0:
            return "actors/player"
        return self.enemy_sprites.get(getattr(f, "enemy_id", ""), "actors/blade")

    def _figure_plain(self, surf, x, y, col):
        super()._figure(surf, x, y, col, None)

    def _figure(self, surf, x, y, col, outline):
        f = self._cur
        if f is None or outline is None:
            return super()._figure(surf, x, y, col, outline)
        key = self.sprite_key(f)
        prof = content.campaign()["enemies"].get(getattr(f, "enemy_id", ""), {}).get("profile", {})
        size = prof.get("display_size") or SPRITE_SIZE.get(key, 32)
        if getattr(f, "enemy_id", "").startswith("god_"):
            size = 48
            pygame.draw.circle(surf, shade(outline, 0.6), (int(x), int(y - size * 0.45)),
                               int(size * 0.55), 1)
        img = self._sprite(key, (size, size))
        if img is None:
            return super()._figure(surf, x, y, col, outline)
        if f.flash > 0:
            img = img.copy()
            img.fill((90, 90, 90), special_flags=pygame.BLEND_RGB_ADD)
        surf.blit(img, (int(x - size / 2), int(y - size + 2)))
        pygame.draw.line(surf, outline, (x - size * 0.3, y + 1), (x + size * 0.3, y + 1), 1)

    # ------------------------------------------------------------ feedback extras
    def feed(self, events) -> None:
        super().feed(events)
        for ev in events:
            k = ev.kind
            f = ev.get("fighter")
            if k == "ward":
                self.say(f, F("ward"), (180, 230, 255), 7)
            elif k == "ward_break":
                self.say(f, F("ward_break"), (180, 230, 255), 7)
                self.burst(f.x, f.y, (180, 230, 255), 10, 80)
            elif k == "floor_pulse":
                self.say(f, F("floor_pulse"), (255, 140, 90), 8, 1.2, dy=-20)
            elif k == "echo_spawn":
                self.flashes.append([ev["x"], ev["y"] - 8, 16, (170, 120, 230), 0.4, 0.4])
            elif k == "phase":
                self.say(f, phase_title(getattr(f, "enemy_id", ""), ev["title"]).upper() or "PHASE", C.GOLD, 9, 1.8, dy=-24)
                self.burst(f.x, f.y, C.GOLD, 24, 140, 0.8, 2.0)
            elif k == "wall_invalid":
                self.say(f, F("wall_invalid"), C.TEXT_DIM, 6)
            elif k == "resolve_spent":
                self.say(f, F("resolve_spent"), C.ROCK_COL, 7, dy=-9)
            elif k == "flow_step":
                self.say(f, F("flow_step"), C.SCISSORS_COL, 7, dy=-9)
            elif k == "script_echo":
                self.say(f, F("script_echo"), C.PAPER_COL, 7, dy=-9)

    # ------------------------------------------------------------ debug (F3)
    def draw_debug_world(self, surf, camp) -> None:
        w = camp.world
        ov = self.ov
        ov.fill((0, 0, 0, 0))
        for r in w.solids:
            pygame.draw.rect(ov, (255, 0, 255, 200), (r.x, r.y, r.w, r.h), 1)
        for f in w.fighters:
            pygame.draw.circle(ov, (80, 255, 120, 230), (int(f.x), int(f.y)), int(f.collider), 1)
            pygame.draw.circle(ov, (255, 230, 60, 230), (int(f.x), int(f.y)), int(f.hurt), 1)
            if f.guarding:
                half = math.radians(f.loadout.shield.half_angle)
                for sgn in (-1, 1):
                    a = f.facing + sgn * half
                    pygame.draw.line(ov, (*C.ROCK_COL, 230), (f.x, f.y),
                                     (f.x + math.cos(a) * 24, f.y + math.sin(a) * 24))
        for sw in w.swings:
            pts = self._arc_points(sw.x, sw.y, sw.angle, math.radians(sw.stage.half_angle),
                                   sw.stage.reach)
            pygame.draw.lines(ov, (60, 220, 255, 230), True, pts, 1)
        for b in w.bolts:
            pygame.draw.circle(ov, (60, 220, 255, 230), (int(b.x), int(b.y)), int(b.spell.radius), 1)
        for g in w.glyphs:
            pygame.draw.circle(ov, (255, 60, 60, 230), (int(g.x), int(g.y)), int(g.spell.radius), 1)
        from .campaign import HUT_RADIUS
        for hut in camp.map.get("huts", []):
            pygame.draw.circle(ov, (255, 255, 255, 90), hut["position"], HUT_RADIUS, 1)
        surf.blit(ov, (0, 0))
