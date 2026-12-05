"""Pygame application: window, scenes (title, pact, loadout, play, results), input."""
from __future__ import annotations

import argparse
import os
import sys

from . import config as C
from .rules import (ALLEGIANCES, BLESSING_INFO, CATALOG_ORDER, DEFAULT_LOADOUTS, Ability,
                    Allegiance, Form, Slot, validate_loadout)
from .world import InputState, Run

SLOT_LABELS = ("Slot 1  (LMB / J)", "Slot 2  (RMB / K)", "Slot 3  (Q / L)  ENHANCED")
PAUSE_ITEMS = ("Resume", "Restart expedition", "Screen shake", "Quit to title", "Quit game")


class App:
    def __init__(self, seed: int | None = None, autoplay: bool = False):
        import pygame
        self.pg = pygame
        pygame.display.init()        # no audio in this prototype: skip mixer init
        pygame.font.init()
        flags = 0 if os.environ.get("SDL_VIDEODRIVER") == "dummy" else pygame.SCALED
        try:
            self.screen = pygame.display.set_mode((C.LOGICAL_W, C.LOGICAL_H), flags)
        except pygame.error:
            self.screen = pygame.display.set_mode((C.LOGICAL_W, C.LOGICAL_H))
        pygame.display.set_caption(C.TITLE)
        from .render import Renderer
        self.r = Renderer(self.screen)
        self.clock = pygame.time.Clock()
        self.seed = seed
        self.autoplay = autoplay
        self.scene = "title"
        self.alleg_idx = 0
        self.loadout: list[Ability] = []
        self.row = 0
        self.run: Run | None = None
        self.paused = False
        self.pause_idx = 0
        self.running = True
        self.accum = 0.0
        self.dash_queued = False
        self.mouse = (0, 0)
        self.result_delay = 0.0

    # ------------------------------------------------------------ helpers
    @property
    def allegiance(self) -> Allegiance:
        return ALLEGIANCES[self.alleg_idx]

    def start_run(self) -> None:
        self.run = Run(self.allegiance, list(self.loadout), seed=self.seed)
        self.scene = "play"
        self.paused = False
        self.accum = 0.0
        self.result_delay = 0.0

    def restart(self) -> None:
        """Fresh Run: every temporary value (HP, rewards, favor, essence) resets."""
        self.loadout = list(self.run.start_abilities) if self.run else self.loadout
        self.start_run()

    def gather_input(self) -> InputState:
        pg = self.pg
        if self.autoplay and self.run:
            from .autoplay import bot_input
            return bot_input(self.run)
        keys = pg.key.get_pressed()
        mx = (keys[pg.K_d] or keys[pg.K_RIGHT]) - (keys[pg.K_a] or keys[pg.K_LEFT])
        my = (keys[pg.K_s] or keys[pg.K_DOWN]) - (keys[pg.K_w] or keys[pg.K_UP])
        buttons = pg.mouse.get_pressed(3)
        fire = (bool(buttons[0] or keys[pg.K_j]), bool(buttons[2] or keys[pg.K_k]),
                bool(keys[pg.K_q] or keys[pg.K_l]))
        dash = self.dash_queued
        self.dash_queued = False
        return InputState(move=(float(mx), float(my)), aim=self.mouse, fire=fire, dash=dash)

    # --------------------------------------------------------------- loop
    def loop(self, max_frames: int | None = None) -> None:
        frames = 0
        while self.running:
            dt = min(C.MAX_FRAME_DT, self.clock.tick(C.TARGET_FPS) / 1000.0)
            self.frame(dt, self.pg.event.get())
            frames += 1
            if max_frames is not None and frames >= max_frames:
                break
        self.pg.quit()

    def frame(self, dt: float, events) -> None:
        pg = self.pg
        self.mouse = pg.mouse.get_pos()
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F3:
                self.r.debug = not self.r.debug
            getattr(self, f"event_{self.scene}")(ev)
        getattr(self, f"update_{self.scene}")(dt)
        getattr(self, f"draw_{self.scene}")()
        pg.display.flip()

    def _click(self, ev) -> bool:
        return ev.type == self.pg.MOUSEBUTTONDOWN and ev.button == 1

    def _confirm(self, ev) -> bool:
        return ev.type == self.pg.KEYDOWN and ev.key in (self.pg.K_RETURN, self.pg.K_KP_ENTER,
                                                         self.pg.K_SPACE)

    # ============================================================== title
    def event_title(self, ev) -> None:
        if self._confirm(ev) or self._click(ev):
            self.scene = "pact"
        elif ev.type == self.pg.KEYDOWN and ev.key == self.pg.K_ESCAPE:
            self.running = False

    def update_title(self, dt) -> None:
        pass

    def draw_title(self) -> None:
        r = self.r
        r.s.fill(C.BG)
        for k, e in enumerate((ALLEGIANCES[0], ALLEGIANCES[1], ALLEGIANCES[2])):
            r.glyph(BLESSING_INFO[e]["element"], C.LOGICAL_W / 2 + (k - 1) * 60, 80, 16)
        r.text(C.TITLE, (C.LOGICAL_W / 2, 140), r.font_xl, C.GOLD, center=True)
        from .render import wrap
        y = 175
        for ln in wrap(r.font_m, C.INTRO, 460):
            r.text(ln, (C.LOGICAL_W / 2, y), r.font_m, C.TEXT, center=True)
            y += 18
        r.text("Press ENTER or click to begin", (C.LOGICAL_W / 2, 260), r.font_m, C.GOLD, center=True)
        r.text("Prototype 0.1 — placeholder art   |   ESC quits", (C.LOGICAL_W / 2, 336),
               r.font_xs, C.TEXT_DIM, center=True)

    # =============================================================== pact
    def _pact_rects(self):
        w, h, gap = 148, 220, 8
        x0 = (C.LOGICAL_W - 4 * w - 3 * gap) // 2
        return [self.pg.Rect(x0 + i * (w + gap), 56, w, h) for i in range(4)]

    def event_pact(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_LEFT, pg.K_a):
                self.alleg_idx = (self.alleg_idx - 1) % 4
            elif ev.key in (pg.K_RIGHT, pg.K_d):
                self.alleg_idx = (self.alleg_idx + 1) % 4
            elif ev.key in (pg.K_1, pg.K_2, pg.K_3, pg.K_4):
                self.alleg_idx = ev.key - pg.K_1
            elif ev.key == pg.K_ESCAPE:
                self.scene = "title"
            elif self._confirm(ev):
                self._choose_pact()
        elif ev.type == pg.MOUSEMOTION:
            for i, rc in enumerate(self._pact_rects()):
                if rc.collidepoint(ev.pos):
                    self.alleg_idx = i
        elif self._click(ev):
            for i, rc in enumerate(self._pact_rects()):
                if rc.collidepoint(ev.pos):
                    self.alleg_idx = i
                    self._choose_pact()

    def _choose_pact(self) -> None:
        self.loadout = list(DEFAULT_LOADOUTS[self.allegiance])
        self.row = 0
        self.scene = "loadout"

    def update_pact(self, dt) -> None:
        pass

    def draw_pact(self) -> None:
        r = self.r
        from .render import ecol, wrap
        r.s.fill(C.BG)
        r.text("Choose your allegiance", (C.LOGICAL_W / 2, 24), r.font_l, C.GOLD, center=True)
        r.text("One pact per expedition. Arrows/1-4 to pick, ENTER or click to accept, ESC back.",
               (C.LOGICAL_W / 2, 44), r.font_xs, C.TEXT_DIM, center=True)
        for i, rc in enumerate(self._pact_rects()):
            a = ALLEGIANCES[i]
            info = BLESSING_INFO[a]
            hot = i == self.alleg_idx
            col = ecol(info["element"])
            self.pg.draw.rect(r.s, (40, 47, 62) if hot else (28, 33, 44), rc, border_radius=4)
            self.pg.draw.rect(r.s, col if hot else C.WALL_COL, rc, 2 if hot else 1, border_radius=4)
            r.glyph(info["element"], rc.centerx, rc.y + 22, 12)
            r.text(info["title"], (rc.centerx, rc.y + 46), r.font_m, col, center=True)
            r.text(f"[{i + 1}]", (rc.right - 6, rc.y + 4), r.font_xs, C.TEXT_DIM, right=True)
            y = rc.y + 60
            for part, color in ((f'"{info["quote"]}"', C.TEXT), (info["rule"], C.GOLD),
                                (info["bonus"], C.TEXT_DIM), (info["favor"], C.TEXT_DIM),
                                (info["evolution"], C.TEXT_DIM)):
                for ln in wrap(r.font_xs, part, rc.w - 14):
                    r.text(ln, (rc.x + 7, y), r.font_xs, color)
                    y += 11
                y += 4
        info = BLESSING_INFO[self.allegiance]
        r.text(f"Selected: {info['title']}", (C.LOGICAL_W / 2, 300), r.font_m, C.TEXT, center=True)

    # ============================================================ loadout
    def _loadout_layout(self):
        R = self.pg.Rect
        rows = []
        for i in range(3):
            y = 62 + i * 66
            rows.append(dict(left=R(150, y + 14, 24, 32), card=R(180, y, 280, 60),
                             right=R(466, y + 14, 24, 32)))
        return rows, R(150, 300, 110, 26), R(330, 300, 160, 26)

    def _cycle(self, i: int, step: int) -> None:
        ab = self.loadout[i]
        idx = CATALOG_ORDER.index((ab.form, ab.primary))
        form, el = CATALOG_ORDER[(idx + step) % len(CATALOG_ORDER)]
        self.loadout[i] = Ability.of(form, el)

    def _begin(self) -> None:
        if not validate_loadout(self.loadout, self.allegiance):
            self.start_run()

    def event_loadout(self, ev) -> None:
        pg = self.pg
        rows, back, begin = self._loadout_layout()
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.row = (self.row - 1) % 4
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.row = (self.row + 1) % 4
            elif ev.key in (pg.K_LEFT, pg.K_a) and self.row < 3:
                self._cycle(self.row, -1)
            elif ev.key in (pg.K_RIGHT, pg.K_d) and self.row < 3:
                self._cycle(self.row, 1)
            elif ev.key == pg.K_ESCAPE:
                self.scene = "pact"
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self._begin()
        elif self._click(ev):
            for i, row in enumerate(rows):
                if row["left"].collidepoint(ev.pos):
                    self.row = i
                    self._cycle(i, -1)
                elif row["right"].collidepoint(ev.pos) or row["card"].collidepoint(ev.pos):
                    self.row = i
                    self._cycle(i, 1)
            if back.collidepoint(ev.pos):
                self.scene = "pact"
            elif begin.collidepoint(ev.pos):
                self._begin()
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 3:
            for i, row in enumerate(rows):
                if row["card"].collidepoint(ev.pos):
                    self._cycle(i, -1)

    def update_loadout(self, dt) -> None:
        pass

    def draw_loadout(self) -> None:
        r = self.r
        from .render import FORM_LETTER, ecol
        r.s.fill(C.BG)
        info = BLESSING_INFO[self.allegiance]
        r.text(f"Loadout — {info['title']}", (C.LOGICAL_W / 2, 22), r.font_l, C.GOLD, center=True)
        r.text("Up/Down select, Left/Right (or click) change ability, ENTER begin, ESC back.",
               (C.LOGICAL_W / 2, 42), r.font_xs, C.TEXT_DIM, center=True)
        rows, back, begin = self._loadout_layout()
        for i, row in enumerate(rows):
            ab = self.loadout[i]
            slot = Slot(i, ab)
            hot = self.row == i
            r.text(SLOT_LABELS[i].split("  ")[0], (140, row["card"].y + 8), r.font_s,
                   C.GOLD if i == 2 else C.TEXT, right=True)
            r.text(SLOT_LABELS[i].split("  ")[1], (140, row["card"].y + 22), r.font_xs, C.TEXT_DIM,
                   right=True)
            if i == 2:
                r.text("x1.3 power, x2 cd", (140, row["card"].y + 34), r.font_xs, C.GOLD, right=True)
            r.button(row["left"], "<", hot)
            r.button(row["right"], ">", hot)
            rc = row["card"]
            self.pg.draw.rect(r.s, (40, 47, 62) if hot else (28, 33, 44), rc, border_radius=4)
            self.pg.draw.rect(r.s, ecol(ab.primary) if hot else C.WALL_COL, rc, 2 if hot else 1,
                              border_radius=4)
            r.glyph(ab.primary, rc.x + 24, rc.centery, 12)
            r.text(ab.name, (rc.x + 46, rc.y + 8), r.font_m, ecol(ab.primary))
            stat = (f"durability {slot.base_power():.0f}" if ab.form is Form.DEFENSE
                    else f"damage {slot.base_power():.0f}")
            r.text(f"{ab.form.value} ({FORM_LETTER[ab.form]})  {ab.primary.value}  —  {stat},"
                   f" cooldown {slot.cooldown():.2f}s", (rc.x + 46, rc.y + 28), r.font_xs, C.TEXT)
        errs = validate_loadout(self.loadout, self.allegiance)
        y = 262
        if errs:
            for e in errs[:2]:
                r.text(e, (C.LOGICAL_W / 2, y), r.font_s, C.HOSTILE, center=True)
                y += 14
        else:
            r.text("Loadout valid. Fusions are offered between rooms.", (C.LOGICAL_W / 2, y),
                   r.font_s, C.PAPER_COL, center=True)
        r.button(back, "Back", False)
        r.button(begin, "Begin Expedition", self.row == 3, enabled=not errs)

    # =============================================================== play
    def _card_rects(self, n: int):
        w, h, gap = 176, 150, 12
        x0 = (C.LOGICAL_W - n * w - (n - 1) * gap) // 2
        return [self.pg.Rect(x0 + i * (w + gap), 110, w, h) for i in range(n)]

    def event_play(self, ev) -> None:
        pg, run = self.pg, self.run
        if self.paused:
            self._event_pause(ev)
            return
        if run.phase in ("reward", "forbidden"):
            if ev.type == pg.KEYDOWN and ev.key in (pg.K_1, pg.K_2, pg.K_3):
                run.choose_reward(ev.key - pg.K_1)
            elif ev.type == pg.KEYDOWN and ev.key == pg.K_x:
                run.skip_reward()
            elif self._click(ev):
                for i, rc in enumerate(self._card_rects(len(run.rewards))):
                    if rc.collidepoint(ev.pos):
                        run.choose_reward(i)
                        break
            elif ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
                self.paused, self.pause_idx = True, 0
            return
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_SPACE:
                self.dash_queued = True
            elif ev.key == pg.K_ESCAPE:
                self.paused, self.pause_idx = True, 0

    def _event_pause(self, ev) -> None:
        pg = self.pg
        rects = self._pause_rects()
        choice = None
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.pause_idx = (self.pause_idx - 1) % len(PAUSE_ITEMS)
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.pause_idx = (self.pause_idx + 1) % len(PAUSE_ITEMS)
            elif ev.key == pg.K_ESCAPE:
                self.paused = False
            elif self._confirm(ev):
                choice = self.pause_idx
        elif ev.type == pg.MOUSEMOTION:
            for i, rc in enumerate(rects):
                if rc.collidepoint(ev.pos):
                    self.pause_idx = i
        elif self._click(ev):
            for i, rc in enumerate(rects):
                if rc.collidepoint(ev.pos):
                    choice = i
        if choice is None:
            return
        item = PAUSE_ITEMS[choice]
        if item == "Resume":
            self.paused = False
        elif item == "Restart expedition":
            self.restart()
        elif item == "Screen shake":
            self.r.shake_enabled = not self.r.shake_enabled
        elif item == "Quit to title":
            self.scene, self.run, self.paused = "title", None, False
        else:
            self.running = False

    def _pause_rects(self):
        return [self.pg.Rect(C.LOGICAL_W / 2 - 90, 110 + i * 32, 180, 26) for i in range(len(PAUSE_ITEMS))]

    def update_play(self, dt) -> None:
        run = self.run
        if self.paused:
            return
        if run.phase in ("victory", "defeat"):
            self.result_delay += dt
            if self.result_delay > 1.0:
                self.scene = "results"
            return
        if self.autoplay and run.phase in ("reward", "forbidden"):
            run.choose_reward(0) or run.skip_reward()
            return
        self.accum += dt
        inp = self.gather_input()
        while self.accum >= C.SIM_DT:
            run.update(C.SIM_DT, inp)
            inp.dash = False             # a dash press is consumed by one step
            self.accum -= C.SIM_DT

    def draw_play(self) -> None:
        r, run = self.r, self.run
        r.draw_run(run, paused=self.paused)
        if run.phase in ("reward", "forbidden"):
            r.dim(175)
            forbidden = run.phase == "forbidden"
            accent = C.UNBLESSED_COL if forbidden else C.GOLD
            r.text("FORBIDDEN POWER" if forbidden else "ROOM CLEARED", (C.LOGICAL_W / 2, 62),
                   r.font_l, accent, center=True)
            r.text(run.message, (C.LOGICAL_W / 2, 88), r.font_s, C.TEXT, center=True)
            for i, (rc, rw) in enumerate(zip(self._card_rects(len(run.rewards)), run.rewards)):
                hot = rc.collidepoint(self.mouse)
                r.card(rc, rw.title(run.build), rw.description(run.build), hot, accent,
                       header=rw.category.upper(), key=f"[{i + 1}]")
            r.text("Press 1-3 or click a card.   X: skip", (C.LOGICAL_W / 2, 280), r.font_s,
                   C.TEXT_DIM, center=True)
        if self.paused:
            r.dim(160)
            r.text("PAUSED", (C.LOGICAL_W / 2, 80), r.font_l, C.GOLD, center=True)
            for i, rc in enumerate(self._pause_rects()):
                label = PAUSE_ITEMS[i]
                if label == "Screen shake":
                    label += ": " + ("On" if r.shake_enabled else "Off")
                r.button(rc, label, i == self.pause_idx)
            r.text("F3 toggles debug hitbox overlay", (C.LOGICAL_W / 2, 290), r.font_xs,
                   C.TEXT_DIM, center=True)

    # ============================================================ results
    def event_results(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_r:
                self.restart()
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.scene, self.run = "pact", None
            elif ev.key == pg.K_ESCAPE:
                self.running = False

    def update_results(self, dt) -> None:
        pass

    def draw_results(self) -> None:
        r, run = self.r, self.run
        r.draw_run(run, paused=True)
        r.dim(200)
        won = run.phase == "victory"
        if won:
            title, col = "VICTORY", C.GOLD
            text = C.BLESSED_VICTORY if run.build.blessed else C.UNBLESSED_VICTORY
        else:
            title, col = "DEFEAT", C.HOSTILE
            text = C.DEFEAT
        r.text(title, (C.LOGICAL_W / 2, 70), r.font_xl, col, center=True)
        r.text(text, (C.LOGICAL_W / 2, 104), r.font_s, C.TEXT, center=True)
        st, b = run.stats, run.build
        prog = ("evolved" if b.evolved else f"{b.favor:.0f}/{C.FAVOR_THRESHOLD:.0f} favor") \
            if b.blessed else ("forbidden power claimed" if b.forbidden_taken
                               else f"{b.essence:.0f}/{C.ESSENCE_THRESHOLD:.0f} essence")
        lines = [f"Pact: {BLESSING_INFO[b.allegiance]['title']}  ({prog})",
                 f"Rooms reached: {run.room_index + 1}/{run.total_rooms}    Time: {run.time:.0f}s",
                 f"Foes defeated: {st['kills']}    Damage dealt: {st['damage_dealt']:.0f}"
                 f"    Damage taken: {st['damage_taken']:.0f}",
                 f"Crits: {st['crits']}  Immune hits: {st['immune_hits']}  Blocks: {st['blocks']}"
                 f"  Dodges: {st['dodges']}  Fusion casts: {st['fusion_procs']}",
                 "Final loadout: " + ", ".join(s.ability.name for s in b.slots)]
        for k, ln in enumerate(lines):
            r.text(ln, (C.LOGICAL_W / 2, 140 + k * 18), r.font_s, C.TEXT, center=True)
        r.text("R: restart expedition (same pact & loadout)    ENTER: choose a new pact    ESC: quit",
               (C.LOGICAL_W / 2, 290), r.font_s, C.GOLD, center=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m prototype", description=C.TITLE)
    parser.add_argument("--seed", type=int, default=None, help="fixed random seed for runs")
    parser.add_argument("--autoplay", action="store_true",
                        help="demo: a scripted pilot plays (not a human playtest)")
    parser.add_argument("--frames", type=int, default=None,
                        help="exit after N frames (for smoke tests)")
    parser.add_argument("--headless", action="store_true",
                        help="use SDL's dummy video driver (no window)")
    args = parser.parse_args(argv)
    if args.headless:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    try:
        app = App(seed=args.seed, autoplay=args.autoplay)
    except ImportError:
        print("pygame is not installed. Run: python -m pip install -r prototype/requirements.txt",
              file=sys.stderr)
        return 1
    if args.autoplay:
        app.alleg_idx = 0
        app._choose_pact()
        app.start_run()
    app.loop(max_frames=args.frames)
    return 0
