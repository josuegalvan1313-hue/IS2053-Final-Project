"""World rendering (Prototype 0.2): procedural placeholder art on a 640x360
surface, scaled by `ui.Display`. Reads simulation state; never changes rules.

Text attached to the world (popups, enemy status, pickup labels) is drawn
afterwards at NATIVE resolution by `draw_world_labels`, so it stays sharp.
"""
from __future__ import annotations

import math
import random

import pygame

from . import config as C
from .rules import Form
from .ui import Display, UI, draw_glyph, ecol, shade

STATUS_COLORS = {"OPEN": C.OPENING_COL, "GUARD": C.GUARD_COL, "STAGGER": C.OPENING_COL,
                 "WINDUP": C.HOSTILE, "CASTING": C.HOSTILE, "RECOVER": C.TEXT_DIM}


def _half(t: dict) -> float:
    h = t.get("half", t.get("half_angle", 45))
    return math.radians(h) if h > 3.2 else h


class WorldRenderer:
    def __init__(self):
        self.surf = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H))
        self.particles: list[dict] = []
        self.debug = False
        self.shake_enabled = True
        self.vignette = 0.0
        self.t = 0.0
        self.rng = random.Random(7)

    # ------------------------------------------------------------ feedback
    def feed(self, events, run) -> list[str]:
        """Turn simulation events into particles; returns sound names to play."""
        sounds = []
        p = run.world.player
        for ev in events:
            k = getattr(ev, "kind", None)
            g = ev.get if hasattr(ev, "get") else (lambda key, d=None: d)
            x, y = g("x", p.x), g("y", p.y)
            if k == "rejected":
                self._burst(x, y - 14, C.REJECT_COL, 10, "shard", speed=70)
                self._ring(x, y - 12, C.REJECT_COL, 14, 0.35)
                c = g("counter")
                self.particles.append(dict(kind="glyph", x=x + 14, y=y - 30, vx=0, vy=-14,
                                           life=1.4, max=1.4, element=c, size=4))
                sounds.append("reject")
            elif k == "hit":
                res = g("result")
                if res is not None and res.breakthrough:
                    self._ring(x, y - 12, C.OPENING_COL, 18, 0.4, kind="crack")
                    self._burst(x, y - 12, C.OPENING_COL, 10, "spark", speed=110)
                    sounds.append("opening")
                elif res is not None and res.critical:
                    self._burst(x, y - 12, C.GOLD, 12, "spark", speed=120)
                    self._ring(x, y - 12, C.GOLD, 14, 0.3)
                    sounds.append("crit")
                else:
                    self._burst(x, y - 12, C.TEXT, 4, "spark", speed=70)
                    sounds.append("hit")
            elif k == "guarded":
                self._burst(x, y - 12, C.GUARD_COL, 9, "spark", speed=90)
                self._ring(x, y - 12, C.GUARD_COL, 10, 0.25)
                sounds.append("guard")
            elif k == "block":
                parried = g("parried", False)
                col = C.OPENING_COL if parried else C.GUARD_COL
                self._ring(p.x, p.y - 9, col, 30 if parried else 22, 0.35 if parried else 0.22)
                if parried:
                    self._burst(p.x, p.y - 9, col, 14, "spark", speed=140)
                sounds.append("parry" if parried else "block")
            elif k == "resonance":
                self._burst(x, y - 14, C.PAPER_COL, 14, "spark", speed=110)
                self._ring(x, y - 14, C.PAPER_COL, 20, 0.35)
            elif k == "stagger":
                tgt = g("target")
                if tgt is not None:
                    self._burst(tgt.x, tgt.y - 20, C.OPENING_COL, 6, "star", speed=50)
            elif k == "hurt":
                self.vignette = 0.6
                sounds.append("hurt")
            elif k == "kill":
                self._ring(x, y - 8, C.TEXT_DIM, 16, 0.4, kind="puff")
                self._burst(x, y - 8, C.TEXT_DIM, 8, "shard", speed=60)
            elif k == "penalty":
                sounds.append("penalty")
            elif k == "rank_up":
                sounds.append("rank_up")
            elif k == "dodge":
                self._ring(p.x, p.y - 9, C.SCISSORS_COL, 16, 0.25)
        return sounds

    def _burst(self, x, y, col, n, kind, speed=80.0):
        for _ in range(n):
            a = self.rng.uniform(0, math.tau)
            sp = self.rng.uniform(0.4, 1.0) * speed
            life = self.rng.uniform(0.25, 0.55)
            self.particles.append(dict(kind=kind, x=x, y=y, vx=math.cos(a) * sp,
                                       vy=math.sin(a) * sp - (30 if kind == "shard" else 0),
                                       life=life, max=life, color=col, size=2))

    def _ring(self, x, y, col, r, life, kind="ring"):
        self.particles.append(dict(kind=kind, x=x, y=y, vx=0, vy=0, life=life, max=life,
                                   color=col, size=r))

    def update(self, dt: float) -> None:
        self.t += dt
        self.vignette = max(0.0, self.vignette - dt * 1.5)
        for pt in self.particles:
            pt["life"] -= dt
            pt["x"] += pt["vx"] * dt
            pt["y"] += pt["vy"] * dt
            if pt["kind"] == "shard":
                pt["vy"] += 160 * dt
            else:
                pt["vx"] *= max(0.0, 1 - 3 * dt)
                pt["vy"] *= max(0.0, 1 - 3 * dt)
        self.particles = [pt for pt in self.particles if pt["life"] > 0]

    def shake_offset(self, world) -> tuple[float, float]:
        if not self.shake_enabled or world.shake <= 0:
            return 0.0, 0.0
        return (round(math.sin(self.t * 91) * world.shake * 0.6),
                round(math.cos(self.t * 77) * world.shake * 0.6))

    # ------------------------------------------------------------ world
    def draw_world(self, run, target=None) -> pygame.Surface:
        w = run.world
        surf = self.surf
        ax, ay, aw, ah = C.ARENA
        surf.fill(C.BG)
        for ty in range(ay, ay + ah, C.TILE):
            for tx in range(ax, ax + aw, C.TILE):
                col = C.FLOOR if ((tx // C.TILE) + (ty // C.TILE)) % 2 == 0 else C.FLOOR_ALT
                pygame.draw.rect(surf, col, (tx, ty, C.TILE, C.TILE))
        for r in w.layout.walls:
            pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y, r.w, r.h))
        pygame.draw.rect(surf, C.WALL_TOP, (ax - 1, ay - 1, aw + 2, ah + 2), 1)
        pygame.draw.rect(surf, C.WALL_DARK, (0, w.layout.entry[1] - 20, C.WALL, 40))
        d = w.layout.door
        if w.door_open:
            pygame.draw.rect(surf, C.FLOOR_ALT, (d.x, d.y, d.w, d.h))
            pulse = 0.6 + 0.4 * math.sin(self.t * 6)
            pygame.draw.rect(surf, shade(C.GOLD, pulse), (d.x, d.y, d.w, d.h), 2)
            cx, cy = d.x - 14, d.y + d.h / 2
            pygame.draw.polygon(surf, C.GOLD, [(cx, cy - 6), (cx + 8, cy), (cx, cy + 6)])
        else:
            pygame.draw.rect(surf, C.WALL_DARK, (d.x, d.y, d.w, d.h))
            for k in range(4):
                yy = d.y + 6 + k * 12
                pygame.draw.line(surf, shade(C.GOLD, 0.6), (d.x + 2, yy), (d.x + d.w - 3, yy), 2)

        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        p = w.player
        # ground: stations, pickups, shadows, telegraphs, glyphs, fields, markers
        for st in w.stations:
            self._draw_station(ov, st)
        for pk in w.pickups:
            self._draw_pickup(ov, pk)
        for f in w.fields:
            self._draw_field(ov, f)
        for gl in w.glyphs:
            self._draw_glyph_effect(ov, gl)
        pygame.draw.ellipse(ov, C.SHADOW, (p.x - 7, p.y - 3, 14, 6))
        for e in w.enemies:
            sz = e.look.get("size", 10) * (1.6 if e.boss else 1.0)
            pygame.draw.ellipse(ov, C.SHADOW, (e.x - sz, e.y - sz * 0.35, sz * 2, sz * 0.7))
            self._draw_spawn_or_tele(ov, e)
        if target is not None and target.hp > 0:
            r = target.hurt + 5 + math.sin(self.t * 8)
            pygame.draw.circle(ov, (*C.FRIENDLY, 200), (int(target.x), int(target.y)), int(r), 1)
        for m in w.markers:
            self._draw_marker(ov, m)
        for a in p.afterimages:
            alpha = int(150 * a[2] / 0.25)
            self._player_shape(ov, a[0], a[1], (150, 170, 220, alpha), None)
        for b in w.bolts:
            pygame.draw.circle(ov, (0, 0, 0, 70), (int(b.x), int(b.y)), max(1, int(b.radius)))
        surf.blit(ov, (0, 0))

        items = [(r.bottom, 0, r) for r in w.layout.pillars]
        items.append((p.y, 1, p))
        items += [(e.y, 2, e) for e in w.enemies]
        items += [(b.y, 3, b) for b in w.bolts]
        items.sort(key=lambda t: (t[0], t[1]))
        for _, kind, obj in items:
            if kind == 0:
                self._draw_pillar(surf, obj)
            elif kind == 1:
                self._draw_player(surf, w)
            elif kind == 2:
                self._draw_enemy(surf, obj)
            else:
                self._draw_bolt(surf, obj)

        fx = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for s in w.strikes:
            self._draw_strike(fx, s)
        self._draw_wards(fx, p)
        for e in w.enemies:
            self._draw_enemy_status(fx, e)
        self._draw_particles(fx)
        surf.blit(fx, (0, 0))
        if self.debug:
            self._draw_debug(surf, w)
        return surf

    def present(self, screen: pygame.Surface, disp: Display) -> None:
        screen.fill((6, 7, 10))
        s = disp.scale
        size = (int(round(C.LOGICAL_W * s)), int(round(C.LOGICAL_H * s)))
        if s >= 1 and float(s).is_integer():
            img = pygame.transform.scale(self.surf, size)
        else:
            img = pygame.transform.smoothscale(self.surf, size)
        sx, sy = disp.world_to_screen(0, 0)
        clip = disp.ui_rect(0, 0, C.LOGICAL_W, C.LOGICAL_H)
        screen.set_clip(clip)
        screen.blit(img, (int(round(sx)), int(round(sy))))
        screen.set_clip(None)

    # ------------------------------------------------------------ pieces
    def _draw_pillar(self, surf, r):
        h = 14
        pygame.draw.rect(surf, C.WALL_DARK, (r.x, r.y - h + r.h, r.w, h))
        pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y - h, r.w, r.h))
        pygame.draw.rect(surf, C.WALL_TOP, (r.x, r.y - h, r.w, r.h), 1)

    def _draw_station(self, ov, st):
        x, y = int(st.x), int(st.y)
        if st.kind == "merchant":
            pygame.draw.rect(ov, (92, 66, 44), (x - 22, y - 6, 44, 12))
            for k in range(5):
                col = C.GOLD if k % 2 == 0 else (150, 70, 60)
                pygame.draw.rect(ov, col, (x - 24 + k * 10, y - 26, 10, 8))
            pygame.draw.line(ov, (70, 50, 34), (x - 22, y - 18), (x - 22, y - 6), 2)
            pygame.draw.line(ov, (70, 50, 34), (x + 22, y - 18), (x + 22, y - 6), 2)
            pygame.draw.circle(ov, C.GOLD, (x - 8, y - 9), 3)
            pygame.draw.circle(ov, C.PAPER_COL, (x + 6, y - 9), 3)
        elif st.kind == "forge":
            glow = 120 + int(60 * math.sin(self.t * 5))
            pygame.draw.circle(ov, (255, 140, 60, 60), (x, y - 8), 22)
            pygame.draw.polygon(ov, (110, 116, 130), [(x - 16, y - 14), (x + 18, y - 14),
                                                      (x + 10, y - 8), (x - 10, y - 8)])
            pygame.draw.rect(ov, (80, 86, 98), (x - 6, y - 8, 12, 10))
            pygame.draw.rect(ov, (90, 96, 110), (x - 12, y + 2, 24, 4))
            pygame.draw.circle(ov, (255, glow, 60), (x + 16, y - 20), 4)
        else:
            pygame.draw.rect(ov, C.WALL_TOP, (x - 6, y - 30, 12, 30))
            pygame.draw.rect(ov, C.WALL_COL, (x - 10, y - 2, 20, 4))
            col = C.GOLD if "Shrine" in st.label else C.UNBLESSED_COL
            pygame.draw.circle(ov, (*col, 90 + int(50 * math.sin(self.t * 3))), (x, y - 34), 7)
            pygame.draw.circle(ov, col, (x, y - 34), 7, 1)

    def _draw_pickup(self, ov, pk):
        x, y = int(pk.x), int(pk.y)
        bob = math.sin(self.t * 5 + x) * 1.5
        if pk.kind == "gold":
            pygame.draw.circle(ov, C.GOLD, (x, int(y - 4 + bob)), 3)
            pygame.draw.circle(ov, shade(C.GOLD, 0.6), (x, int(y - 4 + bob)), 3, 1)
        elif pk.kind == "fragment":
            yy = y - 6 + bob
            pts = [(x, yy - 5), (x + 3, yy), (x, yy + 5), (x - 3, yy)]
            pygame.draw.polygon(ov, C.UNBLESSED_COL, pts)
            pygame.draw.polygon(ov, C.TEXT, pts, 1)
        elif pk.kind == "relic":
            pygame.draw.rect(ov, C.WALL_TOP, (x - 9, y - 4, 18, 6))
            pygame.draw.circle(ov, (*C.UNBLESSED_COL, 70 + int(50 * math.sin(self.t * 4))),
                               (x, y - 14), 13)
            el = pk.payload[1].primary if isinstance(pk.payload, tuple) else None
            draw_glyph(ov, el, x, y - 14 + bob, 5)
        else:
            pygame.draw.circle(ov, C.HP_COL, (x, y - 4), 3)

    def _draw_field(self, ov, f):
        col = C.HOSTILE if f.hostile else ecol(f.elements[0])
        frac = max(0.0, f.life / max(0.01, f.max_life))
        a = int(60 + 60 * frac)
        if f.kind == "line":
            pygame.draw.line(ov, (*col, a), (f.x0, f.y0), (f.x1, f.y1), max(2, int(f.radius * 2)))
            pygame.draw.line(ov, (*col, 230), (f.x0, f.y0), (f.x1, f.y1), 1)
        else:
            pygame.draw.circle(ov, (*col, a), (int(f.x0), int(f.y0)), int(f.radius))
            pygame.draw.circle(ov, (*col, 220), (int(f.x0), int(f.y0)), int(f.radius), 1)

    def _draw_glyph_effect(self, ov, g):
        col = C.HOSTILE if g.hostile else ecol(g.elements[0])
        x, y, r = int(g.x), int(g.y), int(g.radius)
        if not g.fired:
            frac = 1 - max(0.0, g.delay) / max(0.01, g.total)
            pygame.draw.circle(ov, (*col, int(40 + 80 * frac)), (x, y), max(1, int(r * frac)))
            pygame.draw.circle(ov, (*col, 230), (x, y), r, 1)
            if not g.hostile:
                draw_glyph(ov, g.elements[0], x, y, 3)
        else:
            a = int(200 * max(0.0, g.life / 0.25))
            pygame.draw.circle(ov, (*col, a // 2), (x, y), r)
            pygame.draw.circle(ov, (*col, a), (x, y), r + 2, 2)

    def _draw_marker(self, ov, m):
        el = m.get("element")
        col = m.get("color") or (ecol(el) if el is not None else C.GOLD)
        col = tuple(col[:3])
        shape = m.get("shape", "circle")
        x, y = int(m.get("x", 0)), int(m.get("y", 0))
        r = int(m.get("r", 6))
        if shape == "line":
            pygame.draw.line(ov, (*col, 200), (x, y), (int(m.get("x2", x)), int(m.get("y2", y))), 2)
        elif shape == "ring":
            pygame.draw.circle(ov, (*col, 220), (x, y), max(1, r), 1)
        elif shape == "circle":
            pygame.draw.circle(ov, (*col, 90), (x, y), max(1, r))
            pygame.draw.circle(ov, (*col, 230), (x, y), max(1, r), 1)
            if el is not None:
                draw_glyph(ov, el, x, y, max(2, r * 0.5))

    def _draw_spawn_or_tele(self, ov, e):
        x, y = int(e.x), int(e.y)
        if e.spawn_timer > 0:
            total = 1.4 if e.boss else C.ENEMY_SPAWN_TIME
            frac = max(0.0, min(1.0, 1 - e.spawn_timer / total))
            r = int(e.collider + 18 * (1 - frac))
            pygame.draw.circle(ov, (*ecol(e.affinity), int(60 + 120 * frac)), (x, y), max(2, r), 2)
            draw_glyph(ov, e.affinity, x, y - 8, 3 + 5 * frac)
            return
        for t in e.tele or ():
            self._draw_tele(ov, t)

    def _draw_tele(self, ov, t):
        shape = t.get("shape", "ring")
        x, y = t.get("x", 0), t.get("y", 0)
        prog = max(0.0, min(1.0, t.get("progress", 0.5)))
        col = tuple(t.get("color", C.HOSTILE)[:3])
        r = t.get("r", 30)
        if shape in ("ring", "circle"):
            pygame.draw.circle(ov, (*col, int(30 + 80 * prog)), (int(x), int(y)), max(1, int(r * prog)))
            pygame.draw.circle(ov, (*col, 230), (int(x), int(y)), max(1, int(r)), 2)
        elif shape == "arc":
            ang = t.get("angle", 0.0)
            half = _half(t)
            pts = [(x, y)]
            for k in range(13):
                a = ang - half + 2 * half * k / 12
                pts.append((x + math.cos(a) * r, y + math.sin(a) * r))
            pygame.draw.polygon(ov, (*col, int(30 + 80 * prog)), pts)
            pygame.draw.lines(ov, (*col, 230), True, pts, 1)
        elif shape == "line":
            if "x2" in t:
                x2, y2 = t["x2"], t["y2"]
            else:
                ang = t.get("angle", 0.0)
                ln = t.get("length", 60)
                x2, y2 = x + math.cos(ang) * ln, y + math.sin(ang) * ln
            wdt = max(2, int(t.get("width", 8)))
            pygame.draw.line(ov, (*col, int(40 + 80 * prog)), (x, y), (x2, y2), wdt)
            pygame.draw.line(ov, (*col, 230), (x, y), (x2, y2), 1)

    def _player_shape(self, surf, x, y, col, outline):
        cloak = [(x - 7, y), (x + 7, y), (x + 4, y - 14), (x - 4, y - 14)]
        pygame.draw.polygon(surf, col, cloak)
        pygame.draw.circle(surf, col, (int(x), int(y - 17)), 5)
        if outline:
            pygame.draw.polygon(surf, outline, cloak, 1)
            pygame.draw.circle(surf, outline, (int(x), int(y - 17)), 5, 1)

    def _draw_player(self, surf, w):
        p = w.player
        if p.hit_iframes > 0 and int(p.hit_iframes * 30) % 2 == 0:
            return
        body = (62, 74, 102)
        outline = C.FRIENDLY
        a = p.action
        if p.flash > 0:
            body = (225, 235, 255)
        elif a is not None:
            el = a.elements[0] if a.elements else None
            if a.phase == "windup":
                body = (48, 56, 78)
                outline = shade(ecol(el), 0.9)
            elif a.phase == "active":
                body = shade(ecol(el), 0.8)
                outline = (255, 255, 255)
        self._player_shape(surf, p.x, p.y, body, outline)
        fx, fy = math.cos(p.facing), math.sin(p.facing)
        pygame.draw.circle(surf, (30, 34, 46), (int(p.x + fx * 1.5), int(p.y - 17 + fy)), 3)
        pygame.draw.circle(surf, C.GOLD, (int(p.x + fx * 2.5), int(p.y - 17 + fy * 1.5)), 1)
        pygame.draw.circle(surf, C.TEXT, (int(p.x + fx * 11), int(p.y - 9 + fy * 8)), 2)
        if a is not None and a.phase == "windup":
            frac = min(1.0, a.t / max(0.01, a.stage["windup"]))
            pygame.draw.arc(surf, ecol(a.elements[0]), (p.x - 10, p.y - 4, 20, 8), 0,
                            math.tau * frac, 1)

    def _draw_enemy(self, surf, e):
        if e.spawn_timer > 0:
            return
        col = (240, 240, 240) if e.flash > 0 else ecol(e.affinity)
        dark = shade(col, 0.5)
        x, y = e.x, e.y
        size = e.look.get("size", 10) * (1.0 if not e.boss else 1.0)
        shape = e.look.get("shape", "circle")
        ang = math.atan2(e.aim[1], e.aim[0]) if e.aim else 0.0
        out = C.HOSTILE
        if shape == "post":
            pygame.draw.rect(surf, (120, 92, 64), (x - 2, y - size * 2, 4, size * 2))
            pygame.draw.rect(surf, (140, 108, 74), (x - size * 0.8, y - size * 1.6, size * 1.6, 3))
            pygame.draw.circle(surf, col, (int(x), int(y - size * 2)), int(size * 0.5))
            top = y - size * 2.6
        elif shape == "block":
            cy = y - size
            pts = [(x + size * math.cos(math.pi / 6 + k * math.pi / 3),
                    cy + size * math.sin(math.pi / 6 + k * math.pi / 3)) for k in range(6)]
            pygame.draw.polygon(surf, col, pts)
            pygame.draw.polygon(surf, out, pts, 1)
            pygame.draw.line(surf, (40, 30, 22), (x - size * 0.45, cy - 2), (x + size * 0.45, cy - 2), 2)
            top = cy - size - 2
        elif shape == "kite":
            cy = y - size - 4 + 2 * math.sin(self.t * 4 + e.id)
            pts = [(x, cy - size), (x + size * 0.65, cy), (x, cy + size * 0.8), (x - size * 0.65, cy)]
            pygame.draw.polygon(surf, col, pts)
            pygame.draw.polygon(surf, shade(col, 1.2), [pts[0], pts[1], (x, cy)])
            pygame.draw.polygon(surf, out, pts, 1)
            top = cy - size - 3
        elif shape == "chevron":
            cy = y - size
            ca, sa = math.cos(ang), math.sin(ang)

            def rot(px, py):
                return (x + px * ca - py * sa, cy + px * sa + py * ca)
            s = size / 8
            for off in (-4, 4):
                pts = [rot((off - 4) * s, -7 * s), rot((off + 5) * s, 0), rot((off - 4) * s, 7 * s),
                       rot((off - 1) * s, 0)]
                pygame.draw.polygon(surf, col, pts)
                pygame.draw.polygon(surf, out, pts, 1)
            top = cy - size - 3
        elif shape == "knight":
            h = size * 2.2
            body = [(x - size * 0.6, y), (x + size * 0.6, y), (x + size * 0.35, y - h * 0.65),
                    (x - size * 0.35, y - h * 0.65)]
            pygame.draw.polygon(surf, dark, body)
            pygame.draw.polygon(surf, out, body, 1)
            pygame.draw.circle(surf, col, (int(x), int(y - h * 0.78)), max(2, int(size * 0.35)))
            pygame.draw.circle(surf, out, (int(x), int(y - h * 0.78)), max(2, int(size * 0.35)), 1)
            hx, hy = x + math.cos(ang) * size * 0.5, y - h * 0.45 + math.sin(ang) * size * 0.3
            pygame.draw.line(surf, (230, 236, 245), (hx, hy),
                             (hx + math.cos(ang) * size * 1.3, hy + math.sin(ang) * size * 1.3), 2)
            pygame.draw.circle(surf, col, (int(x - math.cos(ang) * 2), int(y - h * 0.45)), 3)
            top = y - h - 3
        elif shape == "colossus":
            cy = y - size * 1.4
            pygame.draw.circle(surf, dark, (int(x), int(cy)), int(size))
            pygame.draw.circle(surf, out, (int(x), int(cy)), int(size), 2)
            rr = size * 1.4 + 2 * math.sin(self.t * 3)
            pygame.draw.ellipse(surf, C.GOLD, (x - rr, cy - rr / 3, rr * 2, rr * 2 / 3), 2)
            draw_glyph(surf, e.affinity, x, cy, size * 0.55, col)
            for k in (-1, 0, 1):
                bx = x + k * size * 0.45
                pygame.draw.polygon(surf, C.GOLD, [(bx - 3, cy - size + 1), (bx + 3, cy - size + 1),
                                                   (bx, cy - size - 6)])
            top = cy - size - 8
        elif shape == "mage":
            h = size * 2.4
            robe = [(x - size * 0.7, y), (x + size * 0.7, y), (x, y - h * 0.8)]
            pygame.draw.polygon(surf, dark, robe)
            pygame.draw.polygon(surf, out, robe, 1)
            pygame.draw.polygon(surf, col, [(x - size * 0.5, y - h * 0.72), (x + size * 0.5, y - h * 0.72),
                                            (x + size * 0.15, y - h)])
            ox = x + math.cos(self.t * 3) * size * 0.9
            oy = y - h * 0.6 + math.sin(self.t * 3) * 3
            pygame.draw.circle(surf, col, (int(ox), int(oy)), max(2, int(size * 0.3)))
            pygame.draw.circle(surf, (255, 255, 255), (int(ox), int(oy)), max(2, int(size * 0.3)), 1)
            top = y - h - 3
        elif shape == "wisp":
            cy = y - size - 4 + 2 * math.sin(self.t * 6 + e.id)
            pygame.draw.circle(surf, shade(col, 0.6), (int(x - math.cos(ang) * 4), int(cy + 2)),
                               max(1, int(size * 0.6)))
            pygame.draw.circle(surf, col, (int(x), int(cy)), max(2, int(size * 0.8)))
            pygame.draw.circle(surf, out, (int(x), int(cy)), max(2, int(size * 0.8)), 1)
            top = cy - size - 2
        elif shape == "sentinel":
            cy = y - size
            pygame.draw.rect(surf, dark, (x - size * 0.6, cy - size, size * 1.2, size * 2))
            pygame.draw.rect(surf, out, (x - size * 0.6, cy - size, size * 1.2, size * 2), 1)
            sx, sy = x + math.cos(ang) * size * 0.8, cy + math.sin(ang) * size * 0.5
            pygame.draw.circle(surf, col, (int(sx), int(sy)), max(3, int(size * 0.7)))
            pygame.draw.circle(surf, C.GUARD_COL, (int(sx), int(sy)), max(3, int(size * 0.7)), 1)
            top = cy - size - 3
        else:
            cy = y - size
            pygame.draw.circle(surf, col, (int(x), int(cy)), int(size))
            pygame.draw.circle(surf, out, (int(x), int(cy)), int(size), 1)
            top = cy - size - 3
        if shape not in ("colossus",):
            draw_glyph(surf, e.affinity, x + size + 4, top + 2, 3)
        frac = max(0.0, e.hp / max(1.0, e.max_hp))
        bw = 20 if not e.boss else 0
        if bw:
            pygame.draw.rect(surf, (18, 21, 29), (x - bw / 2, top - 3, bw, 3))
            pygame.draw.rect(surf, C.HP_COL, (x - bw / 2, top - 3, int(bw * frac), 3))
        if e.elite:
            pygame.draw.circle(surf, C.UNBLESSED_COL, (int(x - size - 4), int(top + 2)), 2)
        e.data["_top"] = top

    def _draw_enemy_status(self, fx, e):
        if e.spawn_timer > 0 or e.hp <= 0:
            return
        size = e.look.get("size", 10)
        cy = e.y - size
        if e.opening > 0:
            r = size + 6 + 1.5 * math.sin(self.t * 14)
            pygame.draw.circle(fx, (*C.OPENING_COL, 230), (int(e.x), int(cy)), int(r), 2)
            for k in range(6):
                a = k * math.tau / 6 + self.t
                pygame.draw.line(fx, (*C.OPENING_COL, 230),
                                 (e.x + math.cos(a) * (r - 3), cy + math.sin(a) * (r - 3)),
                                 (e.x + math.cos(a + 0.2) * (r + 3), cy + math.sin(a + 0.2) * (r + 3)), 1)
        if e.guard > 0:
            ang = math.atan2(e.aim[1], e.aim[0]) if e.aim else 0.0
            half = math.radians(e.guard_half_angle)
            r = size + 7
            rect = (e.x - r, cy - r, r * 2, r * 2)
            pygame.draw.arc(fx, (*C.GUARD_COL, 240), rect, -ang - half, -ang + half, 3)
        if e.stagger > 0:
            for k in range(3):
                a = self.t * 6 + k * math.tau / 3
                sx, sy = e.x + math.cos(a) * 8, e.data.get("_top", cy - size) - 4 + math.sin(a) * 2
                pygame.draw.line(fx, (*C.OPENING_COL, 255), (sx - 2, sy), (sx + 2, sy), 1)
                pygame.draw.line(fx, (*C.OPENING_COL, 255), (sx, sy - 2), (sx, sy + 2), 1)

    def _draw_bolt(self, surf, b):
        col = ecol(b.elements[0])
        x, y = int(b.x), int(b.y - 8)
        r = int(max(2, b.radius))
        glow = pygame.Surface((r * 6, r * 6), pygame.SRCALPHA)
        pygame.draw.circle(glow, (*(C.HOSTILE if b.hostile else col), 70), (r * 3, r * 3), r * 3)
        surf.blit(glow, (x - r * 3, y - r * 3))
        pygame.draw.circle(surf, col, (x, y), r)
        pygame.draw.circle(surf, shade(col, 1.4), (x, y), max(1, r // 2))
        outline = C.PAPER_COL if b.reflected else (C.HOSTILE if b.hostile else C.FRIENDLY)
        pygame.draw.circle(surf, outline, (x, y), r + 1, 1)
        if len(b.elements) > 1:
            pygame.draw.circle(surf, ecol(b.elements[1]), (x, y), r + 3, 1)

    def _draw_strike(self, fx, s):
        col = C.HOSTILE if s.hostile else ecol(s.elements[0])
        frac = max(0.0, s.life / max(0.01, s.max_life))
        alpha = int((100 if s.secondary else 160) * (0.4 + 0.6 * frac))
        oy = -8
        if s.shape == "ring":
            pygame.draw.circle(fx, (*col, alpha // 2), (int(s.x), int(s.y)), int(s.reach))
            pygame.draw.circle(fx, (*(C.HOSTILE if s.hostile else C.FRIENDLY), 220),
                               (int(s.x), int(s.y)), int(s.reach), 2)
            return
        pts = [(s.x, s.y + oy)]
        for k in range(11):
            a = s.angle - s.half_angle + 2 * s.half_angle * k / 10
            pts.append((s.x + math.cos(a) * s.reach, s.y + oy + math.sin(a) * s.reach))
        pygame.draw.polygon(fx, (*col, alpha), pts)
        pygame.draw.lines(fx, (*(C.HOSTILE if s.hostile else C.FRIENDLY), 210), False, pts[1:], 1)
        if len(s.elements) > 1:
            inner = [(s.x + (px - s.x) * 0.7, s.y + oy + (py - s.y - oy) * 0.7) for px, py in pts[1:]]
            pygame.draw.lines(fx, (*ecol(s.elements[1]), 230), False, inner, 2)

    def _draw_wards(self, fx, p):
        cx, cy = int(p.x), int(p.y - 9)
        for i, w in enumerate(p.wards):
            r = 15 + 5 * i
            col = ecol(w.affinity)
            blink = w.life > 0.3 or int(w.life * 20) % 2
            pygame.draw.circle(fx, (*col, 55 if blink else 20), (cx, cy), r)
            frac = w.durability / max(1.0, w.max_durability)
            rect = (cx - r, cy - r, r * 2, r * 2)
            pygame.draw.arc(fx, (*col, 240), rect, math.pi / 2, math.pi / 2 + math.tau * frac, 2)
            pygame.draw.circle(fx, (*C.FRIENDLY, 90), (cx, cy), r, 1)
            if w.parry > 0:
                pygame.draw.circle(fx, (255, 255, 255, 230), (cx, cy), r + 2, 2)

    def _draw_particles(self, fx):
        for pt in self.particles:
            f = max(0.0, pt["life"] / pt["max"])
            col = pt.get("color", C.TEXT)
            k = pt["kind"]
            a = int(255 * f)
            if k in ("ring", "crack", "puff"):
                r = int(pt["size"] * (1.4 - 0.8 * f))
                if k == "puff":
                    pygame.draw.circle(fx, (*col[:3], int(a * 0.4)), (int(pt["x"]), int(pt["y"])), max(1, r))
                else:
                    pygame.draw.circle(fx, (*col[:3], a), (int(pt["x"]), int(pt["y"])), max(1, r), 2)
                if k == "crack":
                    for j in range(5):
                        ang = j * math.tau / 5
                        pygame.draw.line(fx, (*col[:3], a), (pt["x"], pt["y"]),
                                         (pt["x"] + math.cos(ang) * r, pt["y"] + math.sin(ang) * r), 1)
            elif k == "shard":
                pygame.draw.rect(fx, (*col[:3], a), (pt["x"], pt["y"], 2, 2))
            elif k == "star":
                s = 2
                pygame.draw.line(fx, (*col[:3], a), (pt["x"] - s, pt["y"]), (pt["x"] + s, pt["y"]))
                pygame.draw.line(fx, (*col[:3], a), (pt["x"], pt["y"] - s), (pt["x"], pt["y"] + s))
            elif k == "glyph":
                pass   # drawn natively in labels
            else:
                pygame.draw.circle(fx, (*col[:3], a), (int(pt["x"]), int(pt["y"])), 1)

    def _draw_debug(self, surf, w):
        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for r in w.solids:
            pygame.draw.rect(ov, (255, 0, 255, 200), (r.x, r.y, r.w, r.h), 1)
        p = w.player
        pygame.draw.circle(ov, (80, 255, 120, 230), (int(p.x), int(p.y)), int(p.collider), 1)
        pygame.draw.circle(ov, (255, 230, 60, 230), (int(p.x), int(p.y)), int(p.hurt), 1)
        for e in w.enemies:
            pygame.draw.circle(ov, (80, 255, 120, 230), (int(e.x), int(e.y)), int(e.collider), 1)
            pygame.draw.circle(ov, (255, 230, 60, 230), (int(e.x), int(e.y)), int(e.hurt), 1)
        for s in w.strikes:
            col = (255, 60, 60, 220) if s.hostile else (60, 220, 255, 220)
            pygame.draw.circle(ov, col, (int(s.x), int(s.y)), int(s.reach), 1)
            if s.shape != "ring":
                for sg in (-1, 1):
                    a = s.angle + sg * s.half_angle
                    pygame.draw.line(ov, col, (s.x, s.y), (s.x + math.cos(a) * s.reach,
                                                           s.y + math.sin(a) * s.reach))
        for b in w.bolts:
            col = (255, 60, 60, 230) if b.hostile else (60, 220, 255, 230)
            pygame.draw.circle(ov, col, (int(b.x), int(b.y)), max(1, int(b.radius)), 1)
        for g in w.glyphs:
            col = (255, 60, 60, 230) if g.hostile else (60, 220, 255, 230)
            pygame.draw.circle(ov, col, (int(g.x), int(g.y)), int(g.radius), 1)
        for f in w.fields:
            col = (255, 60, 60, 230) if f.hostile else (60, 220, 255, 230)
            if f.kind == "line":
                pygame.draw.line(ov, col, (f.x0, f.y0), (f.x1, f.y1), 1)
            else:
                pygame.draw.circle(ov, col, (int(f.x0), int(f.y0)), int(f.radius), 1)
        surf.blit(ov, (0, 0))

    # ------------------------------------------------------------ native labels
    def draw_world_labels(self, ui: UI, run, target=None) -> None:
        d = ui.d
        w = run.world
        for e in w.enemies:
            if e.spawn_timer > 0 or e.hp <= 0:
                continue
            top = e.data.get("_top", e.y - 24)
            sx, sy = d.world_to_screen(e.x, top - 7)
            status = "OPEN" if e.opening > 0 else ("GUARD" if e.guard > 0 else e.status)
            if status:
                ui.text_at(status, sx, sy, 6.5, STATUS_COLORS.get(status, C.TEXT))
        for pk in w.pickups:
            if pk.kind in ("fragment", "relic") and pk.label:
                sx, sy = d.world_to_screen(pk.x, pk.y - 26)
                ui.text_at(pk.label, sx, sy, 6.5,
                           C.UNBLESSED_COL if pk.kind != "gold" else C.GOLD)
        for st in w.stations:
            sx, sy = d.world_to_screen(st.x, st.y + 12)
            ui.text_at(st.label, sx, sy, 7, C.GOLD)
        for m in w.markers:
            if m.get("label"):
                sx, sy = d.world_to_screen(m.get("x", 0), m.get("y", 0) - m.get("r", 6) - 6)
                el = m.get("element")
                ui.text_at(m["label"], sx, sy, 6, ecol(el) if el is not None else C.GOLD)
        for pt in self.particles:
            if pt["kind"] == "glyph":
                sx, sy = d.world_to_screen(pt["x"], pt["y"])
                draw_glyph(ui.s, pt.get("element"), sx, sy, 4 * d.scale)
                el = pt.get("element")
                ui.text_at(f"use {el.value}" if el is not None else "", sx, sy + 9 * d.scale, 6,
                           ecol(el))
        for pu in w.popups:
            sx, sy = d.world_to_screen(pu.x, pu.y)
            ui.text_at(pu.text, sx, sy, 9 if pu.big else 7, pu.color)
        if self.vignette > 0:
            ov = pygame.Surface(ui.s.get_size(), pygame.SRCALPHA)
            a = int(150 * self.vignette)
            wpx = max(6, int(10 * d.scale))
            rect = d.ui_rect(0, 0, C.LOGICAL_W, C.LOGICAL_H)
            for k in range(4):
                pygame.draw.rect(ov, (200, 40, 40, a // (k + 1)), rect.inflate(-k * wpx, -k * wpx), wpx)
            ui.s.blit(ov, (0, 0))
        if self.debug:
            p = w.player
            ui.text(f"F3 debug  seed {run.seed}  phase {run.phase}  t {run.time:.1f}s  "
                    f"enemies {len(w.enemies)}  bolts {len(w.bolts)}", 20, 300, 6.5)
            ui.text("green collider  yellow hurtbox  cyan friendly  red hostile  magenta solid",
                    20, 309, 6.5, C.TEXT_DIM)
            a = p.action
            if a is not None:
                ui.text(f"action slot {a.slot + 1} stage {a.stage_index + 1} {a.phase} "
                        f"t={a.t:.2f} chain {p.chain.count} win {p.chain.window:.2f}", 20, 318, 6.5)


__all__ = ["WorldRenderer", "Form"]
