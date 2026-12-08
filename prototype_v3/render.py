"""Procedural world rendering for Prototype 0.3 (reads the simulation, never changes rules).

World shapes are drawn on the 640x360 world canvas (pixel art, scaled by the
Display). Labels (floating feedback, state badges, glyph timers) are drawn at
native resolution through the same Display transform so they stay sharp.
"""
from __future__ import annotations

import math
import random

import pygame

from . import config as C
from . import item_icons
from .player_text import data as _text
from .ui import Display, UI, shade


def B(state: str) -> str:
    """State badge label (PKG-004 copy)."""
    return _text()["state_badges"][state]


def F(kind: str, **kw) -> str:
    """Floating combat feedback label (PKG-004 copy)."""
    return _text()["feedback"][kind].format(**kw)

# feedback colours
COL_HIT = (0xF4, 0xF0, 0xE8)
COL_BLOCK = (0xC8, 0xD2, 0xE6)
COL_CHIP = (0xB8, 0xE8, 0xC2)
COL_PARRY = (0xFF, 0xF4, 0xB0)
COL_BREAK = (0xFF, 0x9A, 0x3C)
COL_INTERRUPT = (0xB4, 0x8C, 0xF5)
COL_DODGE = C.SCISSORS_COL
COL_EXPOSED = C.OPEN_COL
COL_KO = (0xFF, 0x50, 0x50)

# Weapons drawn as a stab rather than a swing (see WorldRenderer._fighter).
THRUST_WEAPONS = ("spear",)
# Hold the hilt clear of the body. At an offset of 6 the blade was drawn
# straight through the cloak and feet when aiming down (hilt y-3, tip y+9),
# so a downward aim was invisible while an upward one cleared the head --
# which read as the sword being locked upward.
HAND_REACH = 11      # px from the body to the grip when standing ready
THRUST_PULL = 7      # px the spear draws back during the windup
THRUST_PUSH = 40     # px the spear travels forward during the active frames
                     # (4 + 40 + the 12 px blade reaches ~56 px, close to the
                     #  spear's real 62 px hitbox, so the picture does not lie)


def team_col(team: int):
    return C.TEAM_COLS[team % len(C.TEAM_COLS)]


def state_badge(f) -> tuple[str, tuple]:
    """Short readable state label + colour for a sim.Fighter."""
    st = f.state
    if st == "ko":
        return B("ko"), COL_KO
    if st == "stagger":
        return B("stagger"), COL_EXPOSED
    if st == "hitstun":
        return B("hitstun"), COL_HIT
    if st == "dash":
        return B("dash"), COL_DODGE
    if st == "guard":
        # "PARRY!" is kept for a parry that actually happened (the parry event);
        # the badge only says the window is open.
        return ((B("parry_window"), COL_PARRY) if f.parry_timer > 0
                else (B("guard"), C.ROCK_COL))
    if st == "weapon:windup":
        return B("weapon:windup"), (0xFF, 0xB0, 0x60)
    if st == "weapon:active":
        return B("weapon:active"), (0xFF, 0x70, 0x60)
    if st in ("weapon:recovery", "spell:recovery"):
        return B("weapon:recovery"), C.TEXT_DIM
    if st == "spell:windup":
        return B("spell:windup"), C.PAPER_COL
    return B("default"), C.TEXT_DIM


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max", "col", "size")

    def __init__(self, x, y, vx, vy, life, col, size=1.5):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.max = life
        self.col, self.size = col, size


class FloatText:
    __slots__ = ("x", "y", "text", "col", "life", "max", "size")

    def __init__(self, x, y, text, col, life=0.9, size=7):
        self.x, self.y, self.text, self.col = x, y, text, col
        self.life = self.max = life
        self.size = size


class WorldRenderer:
    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)
        self.debug = False
        self.shake_enabled = True
        self.show_reach = True        # V0.3.1: faint reach band of each fighter's next stage
        self.reset()

    def reset(self) -> None:
        self.particles: list[Particle] = []
        self.texts: list[FloatText] = []
        self.afterimages: list[list] = []        # [x, y, team, life]
        self.flashes: list[list] = []            # [x, y, r, col, life, max]
        self.time = 0.0

    # ------------------------------------------------------------ feedback
    def burst(self, x, y, col, n=10, speed=70, life=0.45, size=1.5):
        for _ in range(n):
            a = self.rng.uniform(0, math.tau)
            s = self.rng.uniform(speed * 0.4, speed)
            self.particles.append(Particle(x, y - 8, math.cos(a) * s, math.sin(a) * s,
                                           self.rng.uniform(life * 0.6, life), col, size))

    def say(self, f, text, col, size=7, life=0.9, dy=0.0):
        self.texts.append(FloatText(f.x + self.rng.uniform(-4, 4), f.y - 26 + dy, text, col,
                                    life, size))

    def feed(self, events) -> None:
        """Turn simulation events into floating text, particles and flashes."""
        chip_keys = set()
        for ev in events:
            if ev.kind == "block" and ev.get("chip", 0) > 0:
                chip_keys.add((ev["fighter"].fid, round(ev["chip"], 3)))
        for ev in events:
            k = ev.kind
            if k == "hit":
                f = ev["fighter"]
                key = (f.fid, round(ev["damage"], 3))
                if key in chip_keys:
                    chip_keys.discard(key)        # shown as CHIP by the block event
                    continue
                self.say(f, F("hit", damage=f"{ev['damage']:.0f}"), COL_HIT, 8)
                self.burst(f.x, f.y, team_col(ev["attacker"].team), 8, 80)
            elif k == "block":
                f = ev["fighter"]
                self.say(f, F("block", guard_damage=f"{ev['guard_damage']:.0f}"), COL_BLOCK, 6)
                if ev.get("chip", 0) > 0:
                    self.say(f, F("chip", damage=f"{ev['chip']:.0f}"), COL_CHIP, 6, dy=-9)
                self.burst(f.x + math.cos(f.facing) * 12, f.y + math.sin(f.facing) * 12,
                           C.ROCK_COL, 6, 60, 0.3)
            elif k == "parry":
                f = ev["fighter"]
                self.say(f, F("parry"), COL_PARRY, 10, 1.1)
                self.flashes.append([f.x, f.y - 9, 20, COL_PARRY, 0.25, 0.25])
                self.burst(f.x, f.y, COL_PARRY, 14, 110)
            elif k == "guard_break":
                f = ev["fighter"]
                self.say(f, F("guard_break"), COL_BREAK, 9, 1.2)
                self.burst(f.x, f.y, C.ROCK_COL, 16, 120, 0.6, 2.0)
            elif k == "interrupted":
                f = ev["fighter"]
                self.say(f, F("interrupted"), COL_INTERRUPT, 8, 1.1, dy=-9)
                self.burst(f.x, f.y, C.PAPER_COL, 10, 70)
            elif k == "armor":
                f = ev["fighter"]
                self.say(f, F("armor"), (0xB8, 0xC4, 0xD8), 7, 0.8, dy=-9)
                self.burst(f.x, f.y, (0xB8, 0xC4, 0xD8), 6, 50, 0.3)
            elif k == "dodge":
                self.say(ev["fighter"], F("dodge"), COL_DODGE, 7)
            elif k == "whiff":                       # V0.3.1: empty swings are visible
                self.say(ev["fighter"], F("whiff"), C.TEXT_DIM, 6, 0.6, dy=-9)
            elif k == "exposed":
                self.say(ev["fighter"], F("exposed"), COL_EXPOSED, 8, 1.0, dy=-18)
            elif k == "ko":
                f = ev["fighter"]
                self.say(f, F("ko"), COL_KO, 12, 1.6, dy=-10)
                self.burst(f.x, f.y, COL_KO, 24, 130, 0.8, 2.0)
            elif k == "glyph_fire":
                self.flashes.append([ev["x"], ev["y"], 30, C.PAPER_COL, 0.3, 0.3])
                self.burst(ev["x"], ev["y"] + 8, C.PAPER_COL, 14, 90)
            elif k == "cast":
                f = ev["fighter"]
                self.burst(f.x, f.y, C.PAPER_COL, 5, 40, 0.3, 1.0)

    def update(self, dt: float, arena) -> None:
        self.time += dt
        for p in self.particles:
            p.life -= dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vx *= 0.92
            p.vy *= 0.92
        self.particles = [p for p in self.particles if p.life > 0]
        for t in self.texts:
            t.life -= dt
            t.y -= 18 * dt
        self.texts = [t for t in self.texts if t.life > 0]
        for a in self.afterimages:
            a[3] -= dt
        self.afterimages = [a for a in self.afterimages if a[3] > 0]
        for fl in self.flashes:
            fl[4] -= dt
        self.flashes = [fl for fl in self.flashes if fl[4] > 0]
        if arena is not None:
            for f in arena.fighters:
                if f.dash_time > 0 and int(self.time * 60) % 2 == 0:
                    self.afterimages.append([f.x, f.y, f.team, 0.22])

    def shake_offset(self, arena) -> tuple[float, float]:
        if not self.shake_enabled or arena is None or arena.shake <= 0:
            return (0.0, 0.0)
        s = arena.shake * 0.6
        return (round(math.sin(arena.time * 91) * s), round(math.cos(arena.time * 77) * s))

    # ------------------------------------------------------------ world canvas
    def draw_world(self, surf: pygame.Surface, arena) -> None:
        ax, ay, aw, ah = C.ARENA
        surf.fill(C.BG)
        for ty in range(ay, ay + ah, C.TILE):
            for tx in range(ax, ax + aw, C.TILE):
                col = C.FLOOR if ((tx // C.TILE) + (ty // C.TILE)) % 2 == 0 else C.FLOOR_ALT
                pygame.draw.rect(surf, col, (tx, ty, C.TILE, C.TILE))
        for r in arena.walls:
            pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y, r.w, r.h))
        pygame.draw.rect(surf, C.WALL_TOP, (ax - 1, ay - 1, aw + 2, ah + 2), 1)

        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        # ground layer: glyph telegraphs, shadows, exposed rings, flashes
        for g in arena.glyphs:
            self._draw_glyph(ov, g)
        for f in arena.fighters:
            if self.show_reach and not f.ko and (f.action is None or f.action.phase == "windup"):
                # V0.3.1: the reach band of the stage this fighter would use next, so the
                # different equipment ranges are readable while spacing.
                a = f.action
                st = a.stage if (a is not None and a.kind == "weapon") else \
                    f.loadout.weapon.stages[f.combo_next if f.combo_window > 0 else 0]
                pts = self._arc_points(f.x, f.y, f.facing, math.radians(st.half_angle),
                                       st.reach + f.hurt, 14)
                pygame.draw.lines(ov, (*team_col(f.team), 70), False, pts[1:], 1)
            pygame.draw.ellipse(ov, (0, 0, 0, 90), (f.x - 8, f.y - 3, 16, 6))
            if f.exposed:
                self._dashed_ring(ov, f.x, f.y, 13, (*COL_EXPOSED, 230), self.time * 3)
        for a in self.afterimages:
            col = (*team_col(a[2]), int(150 * a[3] / 0.22))
            self._figure(ov, a[0], a[1], col, None)
        for fl in self.flashes:
            frac = fl[4] / fl[5]
            pygame.draw.circle(ov, (*fl[3], int(200 * frac)), (int(fl[0]), int(fl[1])),
                               int(fl[2] * (1.2 - 0.4 * frac)), 2)
        surf.blit(ov, (0, 0))

        # y-sorted pillars and fighters
        items = [(r.bottom, 0, r) for r in arena.pillars]
        items += [(f.y, 1, f) for f in arena.fighters]
        items.sort(key=lambda t: (t[0], t[1]))
        fx = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for _, kind, obj in items:
            if kind == 0:
                self._pillar(surf, obj)
            else:
                self._fighter(surf, fx, obj, arena)
        surf.blit(fx, (0, 0))
        # projectiles and particles on top
        for b in arena.bolts:
            self._bolt(surf, b)
        for p in self.particles:
            a = max(0.0, p.life / p.max)
            col = shade(p.col, 0.5 + 0.5 * a)
            pygame.draw.circle(surf, col, (int(p.x), int(p.y)), max(1, int(p.size * (0.5 + a))))

    def _pillar(self, surf, r):
        h = 14
        pygame.draw.rect(surf, C.WALL_DARK, (r.x, r.y - h + r.h, r.w, h))
        pygame.draw.rect(surf, C.WALL_COL, (r.x, r.y - h, r.w, r.h))
        pygame.draw.rect(surf, C.WALL_TOP, (r.x, r.y - h, r.w, r.h), 1)

    def _figure(self, surf, x, y, col, outline):
        cloak = [(x - 7, y), (x + 7, y), (x + 4, y - 14), (x - 4, y - 14)]
        pygame.draw.polygon(surf, col, cloak)
        pygame.draw.circle(surf, col, (int(x), int(y - 17)), 5)
        if outline:
            pygame.draw.polygon(surf, outline, cloak, 1)
            pygame.draw.circle(surf, outline, (int(x), int(y - 17)), 5, 1)

    def _dashed_ring(self, surf, x, y, r, col, phase=0.0, n=12):
        for k in range(n):
            a0 = phase + k * math.tau / n
            a1 = a0 + math.tau / n * 0.55
            pts = [(x + math.cos(a0 + (a1 - a0) * t / 3) * r,
                    y + math.sin(a0 + (a1 - a0) * t / 3) * r * 0.5) for t in range(4)]
            pygame.draw.lines(surf, col, False, pts, 2)

    def _arc_points(self, cx, cy, ang, half, reach, steps=12):
        pts = [(cx, cy)]
        for k in range(steps + 1):
            a = ang - half + 2 * half * k / steps
            pts.append((cx + math.cos(a) * reach, cy + math.sin(a) * reach))
        return pts

    def _fighter(self, surf, fx, f, arena):
        tc = team_col(f.team)
        x, y = f.x, f.y
        body = (235, 240, 250) if f.flash > 0 else shade(tc, 0.55)
        if f.ko:
            pygame.draw.ellipse(surf, shade(tc, 0.35), (x - 9, y - 5, 18, 8))
            return
        a = f.action
        w = f.loadout.weapon
        heavy = w.key == "heavy"
        # Spears stab instead of swinging. Their hitbox is already a long,
        # narrow cone (14 degrees wide, against the sword's 45), so a
        # sweeping animation never matched what the game actually hits.
        thrusting = w.key in THRUST_WEAPONS
        # weapon telegraph / active arc (world space, centred at the feet like the hitbox)
        if a is not None and a.kind == "weapon":
            st = a.stage
            half = math.radians(st.half_angle)
            if a.phase == "windup":
                prog = min(1.0, a.t / max(1e-6, st.windup))
                pts = self._arc_points(x, y, a.angle, half, st.reach)
                pygame.draw.polygon(fx, (*tc, int(25 + 70 * prog)), pts)
                pygame.draw.lines(fx, (255, 176, 96, 220), False, pts[1:], 1)
                inner = self._arc_points(x, y, a.angle, half, st.reach * prog)
                pygame.draw.polygon(fx, (255, 176, 96, int(40 + 80 * prog)), inner)
            elif a.phase == "active":
                pts = self._arc_points(x, y, a.angle, half, st.reach)
                pygame.draw.polygon(fx, (*shade(tc, 1.6), 115), pts)
                pygame.draw.lines(fx, (*tc, 255), False, pts[1:], 2)
        if a is not None and a.kind == "spell" and a.phase == "windup":
            prog = min(1.0, a.t / max(1e-6, a.spell.windup))
            pygame.draw.circle(fx, (*C.PAPER_COL, 60), (int(x), int(y - 9)), 15)
            rect = pygame.Rect(x - 15, y - 24, 30, 30)
            pygame.draw.arc(fx, (*C.PAPER_COL, 255), rect, -math.pi / 2,
                            -math.pi / 2 + math.tau * prog, 2)
        # body (heavy weapon armour: steel outline while winding up / swinging)
        armored = (a is not None and a.kind == "weapon" and a.phase in ("windup", "active")
                   and getattr(a.stage, "armor", 0) > 0)
        if armored:
            self._figure(fx, x, y, (0, 0, 0, 0), (0xB8, 0xC4, 0xD8, 200))
            pygame.draw.circle(fx, (0xB8, 0xC4, 0xD8, 140), (int(x), int(y - 10)), 13, 1)
        self._figure(surf, x, y, body, tc)
        fxd, fyd = math.cos(f.facing), math.sin(f.facing)
        pygame.draw.circle(surf, (30, 34, 46), (int(x + fxd * 1.5), int(y - 17 + fyd)), 3)
        pygame.draw.circle(surf, C.TEXT, (int(x + fxd * 2.5), int(y - 17 + fyd * 1.5)), 1)
        # weapon blade
        # `wa` is the direction the weapon points this frame and `reach` is how
        # far the grip sits from the body.
        wa = f.facing
        reach = HAND_REACH
        length = 15 if heavy else 12
        width = 4 if heavy else 2
        dim = False
        if a is not None and a.kind == "weapon":
            half = math.radians(a.stage.half_angle)
            if thrusting:
                # A stab: the spear keeps pointing straight at the target and
                # slides back, then drives forward along that same line.
                wa = a.angle
                if a.phase == "windup":
                    prog = min(1.0, a.t / max(1e-6, a.stage.windup))
                    reach = HAND_REACH - THRUST_PULL * prog        # drawn back
                elif a.phase == "active":
                    prog = min(1.0, a.t / max(1e-6, a.stage.active))
                    reach = (HAND_REACH - THRUST_PULL) + THRUST_PUSH * prog
                else:
                    reach = HAND_REACH + 5                          # still out
                    dim = True
            elif a.phase == "windup":
                prog = min(1.0, a.t / max(1e-6, a.stage.windup))
                wa = a.angle - half - 0.8 * prog          # pulled back
            elif a.phase == "active":
                prog = min(1.0, a.t / max(1e-6, a.stage.active))
                wa = a.angle - half + 2 * half * prog      # sweeping
            else:
                wa = a.angle + half
                dim = True
        hx, hy = x + math.cos(wa) * reach, y - 9 + math.sin(wa) * reach
        tx, ty = hx + math.cos(wa) * length, hy + math.sin(wa) * length
        bcol = shade(C.SCISSORS_COL, 0.55) if dim else C.SCISSORS_COL
        # If this weapon has a picture, draw the picture turned to match the
        # aim. Weapons without art fall back to the plain lines below.
        picture = item_icons.held(w.key, wa)
        if picture is not None:
            if dim:
                picture = picture.copy()
                picture.set_alpha(150)      # faded during the recovery frames
            mid_x, mid_y = (hx + tx) / 2, (hy + ty) / 2
            surf.blit(picture, (mid_x - picture.get_width() / 2,
                                mid_y - picture.get_height() / 2))
        else:
            pygame.draw.line(surf, bcol, (hx, hy), (tx, ty), width)
            if heavy:
                pygame.draw.line(surf, shade(bcol, 1.3), (hx, hy), (tx, ty), 1)
            pygame.draw.line(surf, C.GOLD, (hx - math.sin(wa) * 3, hy + math.cos(wa) * 3),
                             (hx + math.sin(wa) * 3, hy - math.cos(wa) * 3), 2)
        # shield
        if f.guarding:
            half = math.radians(f.loadout.shield.half_angle)
            rect = pygame.Rect(x - 14, y - 23, 28, 28)
            low = f.guard_meter < C.GUARD_MAX * 0.3
            col = shade(C.ROCK_COL, 0.7) if low else C.ROCK_COL
            # pygame arcs use counter-clockwise angles with y up
            start, stop = -f.facing - half, -f.facing + half
            pygame.draw.arc(surf, col, rect, start, stop, 4)
            if f.parry_timer > 0:
                pygame.draw.arc(surf, (255, 255, 255), rect.inflate(4, 4), start, stop, 2)
            if low:
                for k in (-1, 0, 1):
                    a0 = f.facing + k * half * 0.5
                    cx, cy = x + math.cos(a0) * 14, y - 9 + math.sin(a0) * 14
                    pygame.draw.line(surf, (40, 30, 24), (cx - 2, cy - 2), (cx + 2, cy + 2), 1)

    def _bolt(self, surf, b):
        x, y = int(b.x), int(b.y - 8)
        r = int(b.spell.radius)
        glow = pygame.Surface((r * 6, r * 6), pygame.SRCALPHA)
        pygame.draw.circle(glow, (*C.PAPER_COL, 70), (r * 3, r * 3), r * 3)
        surf.blit(glow, (x - r * 3, y - r * 3))
        pygame.draw.circle(surf, C.PAPER_COL, (x, y), r)
        pygame.draw.circle(surf, (235, 255, 240), (x, y), max(1, r // 2))
        pygame.draw.circle(surf, team_col(b.team), (x, y), r + 1, 1)

    def _draw_glyph(self, ov, g):
        x, y, r = int(g.x), int(g.y), int(g.spell.radius)
        if g.fired:
            pygame.draw.circle(ov, (*C.PAPER_COL, 120), (x, y), r)
            return
        prog = 1 - g.delay / max(1e-6, g.spell.delay)
        danger = (255, 90, 90)
        pygame.draw.circle(ov, (*danger, int(30 + 60 * prog)), (x, y), int(r * prog))
        pygame.draw.circle(ov, (*C.PAPER_COL, 230), (x, y), r, 2)
        pygame.draw.circle(ov, (*team_col(g.team), 200), (x, y), r + 2, 1)
        # rotating rune ticks
        for k in range(6):
            a = self.time * 2 + k * math.tau / 6
            pygame.draw.line(ov, (*C.PAPER_COL, 220), (x + math.cos(a) * (r - 5), y + math.sin(a) * (r - 5)),
                             (x + math.cos(a) * r, y + math.sin(a) * r), 2)

    # ------------------------------------------------------------ debug (world space)
    def draw_debug(self, surf: pygame.Surface, arena) -> None:
        ov = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H), pygame.SRCALPHA)
        for r in arena.solids:
            pygame.draw.rect(ov, (255, 0, 255, 200), (r.x, r.y, r.w, r.h), 1)
        for f in arena.fighters:
            pygame.draw.circle(ov, (80, 255, 120, 230), (int(f.x), int(f.y)), int(f.collider), 1)
            pygame.draw.circle(ov, (255, 230, 60, 230), (int(f.x), int(f.y)), int(f.hurt), 1)
            if f.guarding:
                half = math.radians(f.loadout.shield.half_angle)
                for s in (-1, 1):
                    a = f.facing + s * half
                    pygame.draw.line(ov, (*C.ROCK_COL, 230), (f.x, f.y),
                                     (f.x + math.cos(a) * 24, f.y + math.sin(a) * 24))
        for sw in arena.swings:
            half = math.radians(sw.stage.half_angle)
            pts = self._arc_points(sw.x, sw.y, sw.angle, half, sw.stage.reach)
            pygame.draw.lines(ov, (60, 220, 255, 230), True, pts, 1)
        for b in arena.bolts:
            pygame.draw.circle(ov, (60, 220, 255, 230), (int(b.x), int(b.y)), int(b.spell.radius), 1)
        for g in arena.glyphs:
            pygame.draw.circle(ov, (255, 60, 60, 230), (int(g.x), int(g.y)), int(g.spell.radius), 1)
        surf.blit(ov, (0, 0))

    # ------------------------------------------------------------ native labels
    def draw_labels(self, ui: UI, disp: Display, arena) -> None:
        for g in arena.glyphs:
            if not g.fired:
                sx, sy = disp.world_to_screen(g.x, g.y)
                ui.text_at(f"{g.delay:.1f}s", sx, sy, 7, (255, 140, 140))
        for f in arena.fighters:
            label, col = state_badge(f)
            sx, sy = disp.world_to_screen(f.x, f.y - 33)
            if label != B("default"):
                ui.text_at(label, sx, sy, 6, col)
            nx, ny = disp.world_to_screen(f.x, f.y + 9)
            ui.text_at(f.name, nx, ny, 5, team_col(f.team))
        for t in self.texts:
            sx, sy = disp.world_to_screen(t.x, t.y)
            a = int(255 * min(1.0, t.life / t.max * 2))
            ui.text_at(t.text, sx, sy, t.size, t.col, alpha=a)
