"""Procedural placeholder rendering (ART.md). Reads simulation state, never changes rules.

Everything is drawn with pygame primitives and the default font on a 640x360
logical surface; the display layer scales it up with nearest-neighbour.
"""
from __future__ import annotations

import math

import pygame

from . import config as C
from .rules import BLESSING_INFO, Element, Form
from .world import Run

ELEMENT_COLORS = {Element.ROCK: C.ROCK_COL, Element.PAPER: C.PAPER_COL,
                  Element.SCISSORS: C.SCISSORS_COL}
FORM_LETTER = {Form.MELEE: "M", Form.RANGED: "R", Form.DEFENSE: "D"}
SLOT_KEYS = ("LMB", "RMB", "Q")


def ecol(e: Element | None):
    return ELEMENT_COLORS.get(e, C.UNBLESSED_COL)


def shade(col, f: float):
    return tuple(max(0, min(255, int(c * f))) for c in col[:3])


def wrap(font: pygame.font.Font, text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if font.size(trial)[0] <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


class Renderer:
    def __init__(self, surface: pygame.Surface):
        self.s = surface
        self.font_xs = pygame.font.Font(None, 13)
        self.font_s = pygame.font.Font(None, 16)
        self.font_m = pygame.font.Font(None, 20)
        self.font_l = pygame.font.Font(None, 30)
        self.font_xl = pygame.font.Font(None, 46)
        self.debug = False
        self.shake_enabled = True
        self.overlay = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        self._glyph_cache: dict = {}

    # ================================================================ basics
    def text(self, txt, pos, font=None, color=C.TEXT, center=False, right=False,
             shadow=True, surf=None):
        font = font or self.font_s
        surf = surf or self.s
        img = font.render(str(txt), True, color)
        x, y = pos
        if center:
            x -= img.get_width() // 2
            y -= img.get_height() // 2
        elif right:
            x -= img.get_width()
        if shadow:
            surf.blit(font.render(str(txt), True, (10, 12, 18)), (x + 1, y + 1))
        surf.blit(img, (x, y))
        return img.get_width()

    def bar(self, x, y, w, h, frac, col, back=(20, 24, 32), border=C.WALL_TOP):
        pygame.draw.rect(self.s, back, (x, y, w, h))
        if frac > 0:
            pygame.draw.rect(self.s, col, (x, y, max(1, int(w * min(1.0, frac))), h))
        pygame.draw.rect(self.s, border, (x, y, w, h), 1)

    def glyph(self, element: Element | None, cx, cy, size, surf=None, color=None, outline=True):
        """Element glyph: Rock hexagon, Paper folded diamond, Scissors crossed chevrons."""
        surf = surf or self.s
        col = color or ecol(element)
        dark = shade(col, 0.45)
        if element is Element.ROCK:
            pts = [(cx + size * math.cos(math.pi / 6 + k * math.pi / 3),
                    cy + size * math.sin(math.pi / 6 + k * math.pi / 3)) for k in range(6)]
            pygame.draw.polygon(surf, col, pts)
            if outline:
                pygame.draw.polygon(surf, dark, pts, 1)
        elif element is Element.PAPER:
            pts = [(cx, cy - size), (cx + size * 0.75, cy), (cx, cy + size), (cx - size * 0.75, cy)]
            pygame.draw.polygon(surf, col, pts)
            pygame.draw.polygon(surf, shade(col, 1.25), [pts[0], pts[1], (cx, cy)])
            if outline:
                pygame.draw.polygon(surf, dark, pts, 1)
            pygame.draw.line(surf, dark, pts[3], pts[1], 1)
        elif element is Element.SCISSORS:
            w = max(2, int(size / 3))
            pygame.draw.line(surf, col, (cx - size, cy - size * 0.8), (cx + size, cy + size * 0.8), w)
            pygame.draw.line(surf, col, (cx - size, cy + size * 0.8), (cx + size, cy - size * 0.8), w)
            pygame.draw.circle(surf, col, (int(cx - size), int(cy - size * 0.8)), max(2, w), 1)
            pygame.draw.circle(surf, col, (int(cx - size), int(cy + size * 0.8)), max(2, w), 1)
        else:  # unblessed: an open ring
            pygame.draw.circle(surf, col, (int(cx), int(cy)), int(size), max(1, int(size / 4)))

    def button(self, rect, label, hot=False, enabled=True, font=None, accent=C.GOLD):
        rect = pygame.Rect(rect)
        fill = (52, 60, 78) if hot and enabled else (36, 42, 56)
        pygame.draw.rect(self.s, fill, rect, border_radius=3)
        pygame.draw.rect(self.s, accent if hot and enabled else C.WALL_COL, rect, 1, border_radius=3)
        self.text(label, rect.center, font or self.font_m, C.TEXT if enabled else C.TEXT_DIM, center=True)

    def dim(self, alpha=170):
        self.overlay.fill((8, 10, 16, alpha))
        self.s.blit(self.overlay, (0, 0))

    # ================================================================= world
    def draw_run(self, run: Run, paused=False):
        world = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H))
        self._draw_world(world, run)
        ox = oy = 0
        if self.shake_enabled and run.shake > 0 and not paused:
            ox = int(round(math.sin(run.time * 91) * run.shake * 0.6))
            oy = int(round(math.cos(run.time * 77) * run.shake * 0.6))
        self.s.fill(C.BG)
        self.s.blit(world, (ox, oy))
        self._draw_hud(run)
        self._draw_banners(run)
        if self.debug:
            self._draw_debug(run)

    def _draw_world(self, surf: pygame.Surface, run: Run):
        ax, ay, aw, ah = C.ARENA
        surf.fill(C.BG)
        for ty in range(ay, ay + ah, C.TILE):
            for tx in range(ax, ax + aw, C.TILE):
                col = C.FLOOR if ((tx // C.TILE) + (ty // C.TILE)) % 2 == 0 else C.FLOOR_ALT
                pygame.draw.rect(surf, col, (tx, ty, C.TILE, C.TILE))
        # Walls: base layer
        for r in run.room.walls:
            pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y, r.w, r.h))
        pygame.draw.rect(surf, C.WALL_TOP, (ax - 1, ay - 1, aw + 2, ah + 2), 1)
        # Entry arch (decorative) and door
        pygame.draw.rect(surf, C.WALL_DARK, (0, run.room.entry[1] - 20, C.WALL, 40))
        d = run.room.door
        if run.door_open:
            pygame.draw.rect(surf, C.FLOOR_ALT, (d.x, d.y, d.w, d.h))
            pulse = 0.6 + 0.4 * math.sin(run.time * 6)
            pygame.draw.rect(surf, shade(C.GOLD, pulse), (d.x, d.y, d.w, d.h), 2)
            cx, cy = d.x - 14, d.y + d.h / 2
            pygame.draw.polygon(surf, C.GOLD, [(cx, cy - 6), (cx + 8, cy), (cx, cy + 6)])
        else:
            pygame.draw.rect(surf, C.WALL_DARK, (d.x, d.y, d.w, d.h))
            for k in range(4):
                yy = d.y + 6 + k * 12
                pygame.draw.line(surf, shade(C.GOLD, 0.6), (d.x + 2, yy), (d.x + d.w - 3, yy), 2)

        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        # Ground layer: shadows, telegraphs, blasts, spawn rings
        p = run.player
        pygame.draw.ellipse(ov, C.SHADOW, (p.x - 7, p.y - 3, 14, 6))
        for e in run.enemies:
            w = e.collider * 2.2
            pygame.draw.ellipse(ov, C.SHADOW, (e.x - w / 2, e.y - w / 5, w, w / 2.5))
            self._draw_telegraph(ov, e, run)
        for bl in run.blasts:
            frac = max(0.0, bl.life / 0.25)
            col = C.HOSTILE if bl.hostile else ecol(bl.elements[0])
            pygame.draw.circle(ov, (*col, int(110 * frac)), (int(bl.x), int(bl.y)), int(bl.radius))
            pygame.draw.circle(ov, (*col, 230), (int(bl.x), int(bl.y)), int(bl.radius * (1.1 - 0.3 * frac)), 2)
        for a in p.afterimages:
            alpha = int(160 * a[2] / 0.25)
            self._draw_player_shape(ov, a[0], a[1], p.facing, (150, 170, 220, alpha), None)
        for pr in run.projectiles:
            pygame.draw.circle(ov, (0, 0, 0, 70), (int(pr.x), int(pr.y)), int(pr.radius))
        surf.blit(ov, (0, 0))

        # Y-sorted sprites: actors by feet, pillars by their base.
        items = [(r.bottom, 0, r) for r in run.room.pillars]
        items.append((p.y, 1, p))
        items += [(e.y, 2, e) for e in run.enemies]
        items += [(pr.y, 3, pr) for pr in run.projectiles]
        items.sort(key=lambda t: (t[0], t[1]))
        for _, kind, obj in items:
            if kind == 0:
                self._draw_pillar(surf, obj)
            elif kind == 1:
                self._draw_player(surf, run)
            elif kind == 2:
                self._draw_enemy(surf, obj, run)
            else:
                self._draw_projectile(surf, obj)

        # Effect layer: melee arcs, shield
        fx = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for m in run.melees:
            self._draw_arc(fx, m)
        if p.shield:
            s = p.shield
            col = ecol(s.affinity)
            r = int(C.DEFENSE["radius"] * (0.8 if s.secondary else 1.0))
            alpha = 90 if s.life > 0.3 or int(s.life * 20) % 2 else 30
            pygame.draw.circle(fx, (*col, alpha), (int(p.x), int(p.y - 9)), r)
            pygame.draw.circle(fx, (*C.FRIENDLY, 220), (int(p.x), int(p.y - 9)), r, 1)
            self.glyph(s.affinity, p.x + r - 2, p.y - 9 - r + 2, 4, surf=fx)
        surf.blit(fx, (0, 0))
        if p.shield:
            s = p.shield
            frac = s.durability / max(1.0, s.max_durability)
            pygame.draw.rect(surf, (20, 24, 32), (p.x - 12, p.y + 5, 24, 3))
            pygame.draw.rect(surf, ecol(s.affinity), (p.x - 12, p.y + 5, int(24 * frac), 3))

        for pu in run.popups:
            font = self.font_m if pu.big else self.font_s
            self.text(pu.text, (pu.x, pu.y), font, pu.color, center=True, surf=surf)

    def _draw_pillar(self, surf, r):
        h = 14
        pygame.draw.rect(surf, C.WALL_DARK, (r.x, r.y - h + r.h, r.w, h))           # front face
        pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y - h, r.w, r.h))                # top face
        pygame.draw.rect(surf, C.WALL_TOP, (r.x, r.y - h, r.w, r.h), 1)
        pygame.draw.line(surf, (25, 29, 38), (r.x, r.bottom), (r.right - 1, r.bottom), 1)

    def _draw_player_shape(self, surf, x, y, facing, col, outline):
        cloak = [(x - 7, y), (x + 7, y), (x + 4, y - 14), (x - 4, y - 14)]
        pygame.draw.polygon(surf, col, cloak)
        pygame.draw.circle(surf, col, (int(x), int(y - 17)), 5)
        if outline:
            pygame.draw.polygon(surf, outline, cloak, 1)
            pygame.draw.circle(surf, outline, (int(x), int(y - 17)), 5, 1)

    def _draw_player(self, surf, run: Run):
        p = run.player
        if p.hit_iframes > 0 and int(p.hit_iframes * 30) % 2 == 0:
            return
        body = (225, 235, 255) if p.flash > 0 else (62, 74, 102)
        self._draw_player_shape(surf, p.x, p.y, p.facing, body, C.FRIENDLY)
        # hood shadow + eyes facing aim
        fx, fy = math.cos(p.facing), math.sin(p.facing)
        pygame.draw.circle(surf, (30, 34, 46), (int(p.x + fx * 1.5), int(p.y - 17 + fy * 1.0)), 3)
        pygame.draw.circle(surf, C.GOLD, (int(p.x + fx * 2.5), int(p.y - 17 + fy * 1.5)), 1)
        # focus orb toward the aim
        pygame.draw.circle(surf, (*C.TEXT,), (int(p.x + fx * 11), int(p.y - 9 + fy * 8)), 2)

    def _draw_enemy(self, surf, e, run: Run):
        if e.spawn_timer > 0:
            return  # drawn as a telegraph on the ground layer
        col = (240, 240, 240) if e.flash > 0 else ecol(e.affinity)
        x, y = e.x, e.y
        if e.guardian:
            cy = y - 22
            pygame.draw.circle(surf, shade(col, 0.55), (int(x), int(cy)), 16)
            pygame.draw.circle(surf, C.HOSTILE, (int(x), int(cy)), 16, 2)
            ring_r = 22 + 2 * math.sin(run.time * 3)
            pygame.draw.ellipse(surf, C.GOLD, (x - ring_r, cy - ring_r / 3, ring_r * 2, ring_r * 2 / 3), 2)
            self.glyph(e.affinity, x, cy, 9, surf=surf, color=col)
            # crown points
            for k in (-1, 0, 1):
                bx = x + k * 7
                pygame.draw.polygon(surf, C.GOLD, [(bx - 3, cy - 15), (bx + 3, cy - 15), (bx, cy - 22)])
            if e.next_affinity is not None and int(run.time * 6) % 2 == 0:
                self.glyph(e.next_affinity, x, cy - 32, 6, surf=surf)
                self.text("SHIFT", (x, cy - 44), self.font_xs, C.GOLD, center=True, surf=surf)
            return
        if e.affinity is Element.ROCK:
            pts = [(x + 11 * math.cos(math.pi / 6 + k * math.pi / 3),
                    y - 11 + 11 * math.sin(math.pi / 6 + k * math.pi / 3)) for k in range(6)]
            pygame.draw.polygon(surf, col, pts)
            pygame.draw.polygon(surf, C.HOSTILE, pts, 1)
            pygame.draw.line(surf, (40, 30, 22), (x - 5, y - 13), (x + 5, y - 13), 2)
            top = y - 24
        elif e.affinity is Element.PAPER:
            bob = 2 * math.sin(run.time * 4 + e.id)
            cy = y - 14 + bob
            pts = [(x, cy - 11), (x + 7, cy), (x, cy + 9), (x - 7, cy)]
            pygame.draw.polygon(surf, col, pts)
            pygame.draw.polygon(surf, shade(col, 1.2), [pts[0], pts[1], (x, cy)])
            pygame.draw.line(surf, shade(col, 0.5), pts[3], pts[1], 1)
            pygame.draw.polygon(surf, C.HOSTILE, pts, 1)
            top = cy - 14
        else:
            a = math.atan2(e.aim[1], e.aim[0]) if e.state in ("windup", "lunge") else \
                math.atan2(run.player.y - y, run.player.x - x)
            cy = y - 10
            ca, sa = math.cos(a), math.sin(a)

            def rot(px, py):
                return (x + px * ca - py * sa, cy + px * sa + py * ca)
            for off in (-4, 4):
                pts = [rot(off - 4, -7), rot(off + 5, 0), rot(off - 4, 7), rot(off - 1, 0)]
                pygame.draw.polygon(surf, col, pts)
                pygame.draw.polygon(surf, C.HOSTILE, pts, 1)
            top = cy - 13
        # label + health (shape + label, never colour alone)
        letter = e.affinity.value[0]
        self.text(letter, (x - 10, top - 6), self.font_xs, ecol(e.affinity), surf=surf)
        frac = max(0.0, e.hp / e.max_hp)
        pygame.draw.rect(surf, (20, 24, 32), (x - 9, top - 3, 18, 3))
        pygame.draw.rect(surf, C.HP_COL, (x - 9, top - 3, int(18 * frac), 3))

    def _draw_telegraph(self, ov, e, run: Run):
        x, y = int(e.x), int(e.y)
        if e.spawn_timer > 0:
            total = 1.4 if e.guardian else C.ENEMY_SPAWN_TIME
            frac = 1 - e.spawn_timer / total
            r = int(e.collider + 18 * (1 - frac))
            pygame.draw.circle(ov, (*ecol(e.affinity), int(60 + 120 * frac)), (x, y), max(2, r), 2)
            self.glyph(e.affinity, x, y - 8, 3 + 5 * frac, surf=ov)
            return
        if e.state != "windup":
            return
        st = e.stats
        total = st.get("windup") or (st["slam_windup"] if e.attack == "slam" else st["burst_windup"])
        frac = max(0.0, min(1.0, 1 - e.timer / total))
        if e.guardian:
            if e.attack == "slam":
                r = st["slam_radius"]
                pygame.draw.circle(ov, (*C.HOSTILE, int(40 + 70 * frac)), (x, y), int(r * frac))
                pygame.draw.circle(ov, (*C.HOSTILE, 220), (x, y), int(r), 2)
            else:
                for k in range(st["burst_orbs"]):
                    a = math.tau * k / st["burst_orbs"] + run.time
                    rr = 20 + 30 * frac
                    pygame.draw.circle(ov, (*C.HOSTILE, 200), (int(x + math.cos(a) * rr), int(y - 22 + math.sin(a) * rr)), 2)
                pygame.draw.circle(ov, (*C.HOSTILE, 160), (x, y - 22), int(24 + 30 * frac), 1)
            return
        if e.affinity is Element.ROCK:
            r = st["slam_radius"]
            pygame.draw.circle(ov, (*C.HOSTILE, int(35 + 70 * frac)), (x, y), int(r * frac))
            pygame.draw.circle(ov, (*C.HOSTILE, 220), (x, y), int(r), 2)
        elif e.affinity is Element.PAPER:
            ex, ey = x + e.aim[0] * 70, y - 14 + e.aim[1] * 70
            pygame.draw.line(ov, (*C.HOSTILE, int(80 + 150 * frac)), (x, y - 14), (ex, ey), 1 + int(2 * frac))
            pygame.draw.circle(ov, (*C.PAPER_COL, int(120 + 100 * frac)), (x, y - 14), int(4 + 6 * frac), 1)
        else:
            length = st["lunge_speed"] * st["lunge_time"]
            ex, ey = x + e.aim[0] * length, y + e.aim[1] * length
            w = int(e.hurt * 2)
            pygame.draw.line(ov, (*C.HOSTILE, int(50 + 80 * frac)), (x, y), (ex, ey), w)
            pygame.draw.line(ov, (*C.HOSTILE, 230), (x, y), (ex, ey), 1)

    def _draw_projectile(self, surf, pr):
        col = ecol(pr.elements[0])
        x, y = int(pr.x), int(pr.y - 8)
        r = int(max(2, pr.radius))
        glow = pygame.Surface((r * 6, r * 6), pygame.SRCALPHA)
        pygame.draw.circle(glow, (*col, 70), (r * 3, r * 3), r * 3)
        surf.blit(glow, (x - r * 3, y - r * 3))
        pygame.draw.circle(surf, col, (x, y), r)
        pygame.draw.circle(surf, shade(col, 1.4), (x, y), max(1, r // 2))
        pygame.draw.circle(surf, C.HOSTILE if pr.hostile else C.FRIENDLY, (x, y), r + 1, 1)
        if len(pr.elements) > 1:
            pygame.draw.circle(surf, ecol(pr.elements[1]), (x, y), r + 3, 1)

    def _draw_arc(self, fx, m):
        col = ecol(m.elements[0])
        frac = max(0.0, m.life / m.max_life)
        alpha = int((110 if m.secondary else 160) * (0.4 + 0.6 * frac))
        pts = [(m.x, m.y - 8)]
        steps = 10
        for k in range(steps + 1):
            a = m.angle - m.half_angle + 2 * m.half_angle * k / steps
            pts.append((m.x + math.cos(a) * m.reach, m.y - 8 + math.sin(a) * m.reach))
        pygame.draw.polygon(fx, (*col, alpha), pts)
        pygame.draw.lines(fx, (*C.FRIENDLY, 200), False, pts[1:], 1)
        if len(m.elements) > 1:
            inner = [(m.x + (px - m.x) * 0.7, m.y - 8 + (py - m.y + 8) * 0.7) for px, py in pts[1:]]
            pygame.draw.lines(fx, (*ecol(m.elements[1]), 230), False, inner, 2)

    # =================================================================== HUD
    def _draw_hud(self, run: Run):
        b, p = run.build, run.player
        pygame.draw.rect(self.s, C.WALL_DARK, (0, 0, C.LOGICAL_W, C.HUD_H))
        pygame.draw.line(self.s, C.WALL_TOP, (0, C.HUD_H - 1), (C.LOGICAL_W, C.HUD_H - 1))
        # HP
        self.text("HP", (6, 4), self.font_s, C.TEXT)
        self.bar(26, 5, 110, 9, p.hp / b.max_hp, C.HP_COL)
        self.text(f"{max(0, p.hp):.0f}/{b.max_hp}", (140, 4), self.font_s, C.TEXT)
        self.text(f"Room {run.room_index + 1}/{run.total_rooms}", (6, 17), self.font_s, C.GOLD)
        # dash readiness
        dash_frac = 1 - p.dash_cd / max(0.01, C.DASH_COOLDOWN * b.mods.dash_cooldown)
        self.text("Dash", (74, 17), self.font_s, C.TEXT if p.dash_cd <= 0 else C.TEXT_DIM)
        self.bar(104, 20, 32, 5, dash_frac, C.TEXT)
        # favor / essence
        info = BLESSING_INFO[b.allegiance]
        mid = 200
        self.glyph(info["element"], mid + 6, 15, 6)
        if b.blessed:
            label = f"{info['god']} Favor" + ("  EVOLVED" if b.evolved else "")
            col = C.GOLD
        else:
            label = "Dungeon Essence" + ("  CLAIMED" if b.forbidden_taken else
                                         "  READY" if b.forbidden_pending else "")
            col = C.UNBLESSED_COL
        self.text(label, (mid + 16, 3), self.font_s, col)
        self.bar(mid + 16, 17, 150, 7, b.progress, col)
        # slots
        size, gap = 26, 4
        x0 = C.LOGICAL_W - 3 * (size + gap) - 4
        for i, slot in enumerate(b.slots):
            x = x0 + i * (size + gap)
            y = 3
            ab = slot.ability
            pygame.draw.rect(self.s, (28, 32, 44), (x, y, size, size))
            if len(ab.elements) > 1:
                self.glyph(ab.elements[0], x + 11, y + 13, 6)
                self.glyph(ab.elements[1], x + 19, y + 18, 4)
            else:
                self.glyph(ab.primary, x + size / 2, y + 13, 7)
            self.text(FORM_LETTER[ab.form], (x + 2, y + size - 10), self.font_xs, C.TEXT)
            if slot.cooldown_left > 0:
                h = int(size * slot.cooldown_fraction)
                cov = pygame.Surface((size, h), pygame.SRCALPHA)
                cov.fill((0, 0, 0, 160))
                self.s.blit(cov, (x, y + size - h))
                self.text(f"{slot.cooldown_left:.1f}", (x + size / 2, y + size / 2), self.font_xs,
                          C.TEXT, center=True)
            border = C.GOLD if slot.enhanced else C.WALL_TOP
            pygame.draw.rect(self.s, border, (x, y, size, size), 2 if slot.enhanced else 1)
            self.text(SLOT_KEYS[i], (x + size - 1, y + 1), self.font_xs, C.TEXT_DIM, right=True)
        donors = sorted(b.slots[C.ENHANCED_SLOT].fusion_donors)
        if donors:
            self.text("+" + "+".join(str(d + 1) for d in donors), (x0 - 4, 10), self.font_s,
                      C.GOLD, right=True)
        # bottom wall: slot names for readability
        names = []
        for i, slot in enumerate(b.slots):
            tag = f"{SLOT_KEYS[i]}: {slot.ability.name}"
            if slot.enhanced:
                tag += " (enhanced"
                tag += ", fused " + "+".join(str(d + 1) for d in donors) if donors else ""
                tag += ")"
            names.append(tag)
        self.text("   |   ".join(names) + "   |   SPACE: dash   ESC: pause",
                  (C.LOGICAL_W / 2, C.LOGICAL_H - 8), self.font_xs, C.TEXT, center=True)
        # guardian bar
        for e in run.enemies:
            if e.guardian and e.spawn_timer <= 0:
                self.text(f"{e.name} — {e.affinity.value}", (C.LOGICAL_W / 2, 40), self.font_s,
                          ecol(e.affinity), center=True)
                self.bar(C.LOGICAL_W / 2 - 120, 48, 240, 6, e.hp / e.max_hp, C.HP_COL)

    def _draw_banners(self, run: Run):
        y = 74
        for text, life, col in run.banners[-3:]:
            a = min(1.0, life * 2)
            c = tuple(int(v * a + 20 * (1 - a)) for v in col[:3])
            self.text(text, (C.LOGICAL_W / 2, y), self.font_m, c, center=True)
            y += 20

    def _draw_debug(self, run: Run):
        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for r in run.solids:
            pygame.draw.rect(ov, (255, 0, 255, 200), (r.x, r.y, r.w, r.h), 1)
        p = run.player
        pygame.draw.circle(ov, (80, 255, 120, 230), (int(p.x), int(p.y)), int(p.collider), 1)
        pygame.draw.circle(ov, (255, 230, 60, 230), (int(p.x), int(p.y)), int(p.hurt), 1)
        for e in run.enemies:
            pygame.draw.circle(ov, (80, 255, 120, 230), (int(e.x), int(e.y)), int(e.collider), 1)
            pygame.draw.circle(ov, (255, 230, 60, 230), (int(e.x), int(e.y)), int(e.hurt), 1)
        for m in run.melees:
            pygame.draw.circle(ov, (60, 220, 255, 200), (int(m.x), int(m.y)), int(m.reach), 1)
            for s in (-1, 1):
                a = m.angle + s * m.half_angle
                pygame.draw.line(ov, (60, 220, 255, 200), (m.x, m.y),
                                 (m.x + math.cos(a) * m.reach, m.y + math.sin(a) * m.reach))
        for pr in run.projectiles:
            col = (255, 60, 60, 230) if pr.hostile else (60, 220, 255, 230)
            pygame.draw.circle(ov, col, (int(pr.x), int(pr.y)), int(max(1, pr.radius)), 1)
        for bl in run.blasts:
            col = (255, 60, 60, 230) if bl.hostile else (60, 220, 255, 230)
            pygame.draw.circle(ov, col, (int(bl.x), int(bl.y)), int(bl.radius), 1)
        if p.shield:
            pygame.draw.circle(ov, (60, 220, 255, 230), (int(p.x), int(p.y)), int(C.DEFENSE["radius"]), 1)
        self.s.blit(ov, (0, 0))
        lines = [f"F3 debug  seed {run.seed}  phase {run.phase}",
                 f"enemies {len(run.enemies)} proj {len(run.projectiles)} t {run.time:.1f}s",
                 "green collider  yellow hurtbox  cyan friendly  red hostile  magenta solid"]
        for k, ln in enumerate(lines):
            self.text(ln, (20, 300 + k * 12), self.font_xs, C.TEXT)

    # ================================================================= cards
    def card(self, rect, title, body, hot=False, accent=C.GOLD, header="", key=""):
        rect = pygame.Rect(rect)
        pygame.draw.rect(self.s, (40, 47, 62) if hot else (30, 35, 47), rect, border_radius=4)
        pygame.draw.rect(self.s, accent if hot else C.WALL_COL, rect, 2 if hot else 1, border_radius=4)
        y = rect.y + 8
        if header:
            self.text(header, (rect.centerx, y + 4), self.font_xs, accent, center=True)
            y += 12
        for ln in wrap(self.font_m, title, rect.w - 14):
            self.text(ln, (rect.centerx, y + 7), self.font_m, C.TEXT, center=True)
            y += 16
        y += 4
        for ln in wrap(self.font_s, body, rect.w - 14):
            self.text(ln, (rect.x + 8, y), self.font_s, C.TEXT_DIM)
            y += 13
        if key:
            self.text(key, (rect.centerx, rect.bottom - 10), self.font_s, accent, center=True)
        return y
