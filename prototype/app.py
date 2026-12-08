"""Pygame application (Prototype 0.2): window, display transform, scenes,
input, HUD and overlays. Game rules live in rules/world/expedition/economy.

Rendering: the world is drawn on a 640x360 surface (render.WorldRenderer)
and scaled by ui.Display; all text/UI is drawn natively on the window.
"""
from __future__ import annotations

import argparse
import os
import sys

from . import config as C
from . import economy as E
from .rules import (COVENANT_INFO, COVENANTS, ELEMENTS, Covenant, Form, catalog_for,
                    counter_element, damage_preview, default_loadout, reject_penalty,
                    rejected_element, resolve_hit, validate_loadout)

SLOT_KEYS = ("LMB", "RMB", "Q")
PAUSE_ITEMS = ("Resume", "Restart expedition", "Screen shake", "Audio", "Quit to title",
               "Quit game")
COV_BY_NAME = {c.value.lower(): c for c in COVENANTS}
TARGET_RADIUS = 45.0          # world px around the cursor for the target panel


def fit(ui, txt: str, width: float, size: float) -> str:
    if ui.width(txt, size) <= width:
        return txt
    while txt and ui.width(txt + "...", size) > width:
        txt = txt[:-1]
    return txt + "..."


class App:
    def __init__(self, seed: int | None = None, autoplay: bool = False,
                 size: tuple[int, int] = (C.WINDOW_W, C.WINDOW_H)):
        import pygame
        self.pg = pygame
        pygame.display.init()
        pygame.font.init()
        self.dummy = os.environ.get("SDL_VIDEODRIVER") == "dummy"
        self.flags = 0 if self.dummy else pygame.RESIZABLE
        self.screen = pygame.display.set_mode(size, self.flags)
        pygame.display.set_caption(f"{C.TITLE} — Prototype {C.VERSION}")
        from .audio import Audio
        from .render import WorldRenderer
        from .ui import UI, Display
        self.disp = Display(*self.screen.get_size())
        self.ui = UI(self.screen, self.disp)
        self.wr = WorldRenderer()
        self.audio = Audio(enabled=not self.dummy)
        self.clock = pygame.time.Clock()
        self.seed = seed
        self.autoplay = autoplay
        self.scene = "title"
        self.cov_idx = 0
        self.loadout = []
        self.sel = 0                 # loadout: selected slot (3 = begin)
        self.run = None
        self.paused = False
        self.pause_idx = 0
        self.running = True
        self.accum = 0.0
        self.pending = dict(press=[False, False, False], dash=False, interact=False)
        self.mouse = (0, 0)
        self._last_poll = None
        self.result_delay = 0.0
        self.shop_sel = 0
        self.forge_slot = 0
        self.forge_sel = 0
        self.target = None

    # ------------------------------------------------------------ helpers
    @property
    def covenant(self) -> Covenant:
        return COVENANTS[self.cov_idx]

    def set_window_size(self, w: int, h: int) -> None:
        self.screen = self.pg.display.set_mode((w, h), self.flags)
        self.disp.resize(*self.screen.get_size())

    def start_run(self) -> None:
        from .expedition import Run
        self.run = Run(self.covenant, [i.copy() for i in self.loadout], seed=self.seed)
        self.scene = "play"
        self.paused = False
        self.accum = 0.0
        self.result_delay = 0.0
        self._clear_pending()
        self.wr.particles.clear()

    def restart(self) -> None:
        """Fresh Run with the same covenant and STARTING loadout: everything resets."""
        if self.run is not None:
            self.loadout = [i.copy() for i in self.run.start_items]
        self.start_run()

    def _clear_pending(self) -> None:
        self.pending = dict(press=[False, False, False], dash=False, interact=False)

    def make_input(self):
        """Current input as an InputState (aim in WORLD coordinates)."""
        from .world import InputState
        pg = self.pg
        keys = pg.key.get_pressed()
        mx = (keys[pg.K_d] or keys[pg.K_RIGHT]) - (keys[pg.K_a] or keys[pg.K_LEFT])
        my = (keys[pg.K_s] or keys[pg.K_DOWN]) - (keys[pg.K_w] or keys[pg.K_UP])
        aim = self.disp.screen_to_world(*self.mouse)
        return InputState(move=(float(mx), float(my)), aim=aim,
                          press=tuple(self.pending["press"]), dash=self.pending["dash"],
                          interact=self.pending["interact"])

    # ------------------------------------------------------------ loop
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
        gp = pg.mouse.get_pos()
        if gp != self._last_poll:
            self._last_poll = gp
            self.mouse = gp
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.set_window_size(max(320, ev.w), max(180, ev.h))
                continue
            if hasattr(ev, "pos"):
                self.mouse = ev.pos
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F3:
                self.wr.debug = not self.wr.debug
                continue
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F4:
                self.audio.toggle()
                continue
            getattr(self, f"event_{self.scene}")(ev)
            if not self.running:
                return
        self.wr.update(dt)
        getattr(self, f"update_{self.scene}")(dt)
        self.ui.begin(self.screen, self.mouse)
        getattr(self, f"draw_{self.scene}")()
        pg.display.flip()

    def _click(self, ev) -> bool:
        return ev.type == self.pg.MOUSEBUTTONDOWN and ev.button == 1

    def _key(self, ev, *keys) -> bool:
        return ev.type == self.pg.KEYDOWN and ev.key in keys

    def _do_click(self, ev) -> bool:
        if self._click(ev):
            action = self.ui.click(ev.pos)
            if callable(action):
                action()
                return True
        return False

    # ============================================================ title
    def event_title(self, ev) -> None:
        pg = self.pg
        if self._key(ev, pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE) or self._click(ev):
            self.scene = "covenant"
        elif self._key(ev, pg.K_ESCAPE):
            self.running = False

    def update_title(self, dt) -> None:
        pass

    def draw_title(self) -> None:
        ui = self.ui
        self.screen.fill(C.BG)
        for k, e in enumerate(ELEMENTS):
            ui.glyph(e, 320 + (k - 1) * 60, 80, 14)
        ui.text(C.TITLE, 320, 128, 22, C.GOLD, align="center")
        ui.text(f"Prototype {C.VERSION}", 320, 156, 8, C.TEXT_DIM, align="center")
        y = 180
        for ln in ui.wrap(C.INTRO, 440, 10):
            ui.text(ln, 320, y, 10, C.TEXT, align="center")
            y += 14
        ui.text("Press ENTER or click to begin", 320, 250, 10, C.GOLD, align="center")
        ui.text("Placeholder procedural art  |  F4 audio  |  ESC quits", 320, 336, 7,
                C.TEXT_DIM, align="center")

    # ============================================================ covenant select
    def _cov_rect(self, i):
        w, gap = 152, 6
        x0 = (640 - 4 * w - 3 * gap) / 2
        return x0 + i * (w + gap), 40, w, 280

    def event_covenant(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_LEFT, pg.K_a):
                self.cov_idx = (self.cov_idx - 1) % 4
            elif ev.key in (pg.K_RIGHT, pg.K_d):
                self.cov_idx = (self.cov_idx + 1) % 4
            elif ev.key in (pg.K_1, pg.K_2, pg.K_3, pg.K_4):
                self.cov_idx = ev.key - pg.K_1
            elif ev.key == pg.K_ESCAPE:
                self.scene = "title"
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self._choose_covenant()
        elif ev.type == pg.MOUSEMOTION:
            for i in range(4):
                if self.disp.ui_rect(*self._cov_rect(i)).collidepoint(ev.pos):
                    self.cov_idx = i
        elif self._click(ev):
            for i in range(4):
                if self.disp.ui_rect(*self._cov_rect(i)).collidepoint(ev.pos):
                    self.cov_idx = i
                    self._choose_covenant()

    def _choose_covenant(self) -> None:
        self.loadout = default_loadout(self.covenant)
        self.sel = 0
        self.scene = "loadout"

    def update_covenant(self, dt) -> None:
        pass

    def draw_covenant(self) -> None:
        from .ui import ecol
        ui = self.ui
        self.screen.fill(C.BG)
        ui.text("Choose your path", 320, 8, 14, C.GOLD, align="center")
        ui.text("A covenant is binding for the whole expedition. Divine ranks are earned by "
                "surviving dungeon milestones, never by counting actions.", 320, 28, 6.5,
                C.TEXT_DIM, align="center")
        for i, cov in enumerate(COVENANTS):
            info = COVENANT_INFO[cov]
            x, y, w, h = self._cov_rect(i)
            hot = i == self.cov_idx
            col = ecol(info["element"])
            ui.rect(x, y, w, h, (40, 47, 62) if hot else (28, 33, 44), radius=3)
            ui.rect(x, y, w, h, col if hot else C.WALL_COL, border=1.5 if hot else 1, radius=3)
            ui.glyph(info["element"], x + w / 2, y + 16, 9)
            ui.text(info["title"], x + w / 2, y + 30, 9, col, align="center")
            ui.text(f"[{i + 1}]", x + w - 4, y + 3, 6, C.TEXT_DIM, align="right")
            yy = y + 44
            yy = ui.para(f'"{info["quote"]}"', x + 6, yy, w - 12, 6.5, C.TEXT) + 2
            yy = ui.para(info["style"], x + 6, yy, w - 12, 6.5, C.TEXT_DIM) + 2
            yy = ui.para(info["rule"], x + 6, yy, w - 12, 6.5, C.GOLD) + 3
            if cov is Covenant.UNBLESSED:
                ui.text("Your own path:", x + 6, yy, 6.5, C.UNBLESSED_COL)
            else:
                ui.text("Ranks (earned at milestones):", x + 6, yy, 6.5, col)
            yy += 9
            for r, (name, desc) in enumerate(info["ranks"]):
                tag = name if cov is Covenant.UNBLESSED else f"{r}. {name}"
                ui.text(tag, x + 6, yy, 6.5, C.TEXT)
                yy = ui.para(desc, x + 8, yy + 8, w - 14, 5.6, C.TEXT_DIM, line=6.6) + 2
        ui.text("Arrows / 1-4 select   ENTER or click accept   ESC back", 320, 330, 7,
                C.TEXT_DIM, align="center")

    # ============================================================ loadout
    def _cycle(self, i: int, step: int) -> None:
        cat = catalog_for(self.covenant)
        cur = self.loadout[i]
        idx = next((k for k, it in enumerate(cat)
                    if it.moveset == cur.moveset and it.elements == cur.elements), 0)
        self.loadout[i] = cat[(idx + step) % len(cat)].copy()

    def _begin(self) -> None:
        if not validate_loadout(self.loadout, self.covenant):
            self.start_run()

    def event_loadout(self, ev) -> None:
        pg = self.pg
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w, pg.K_TAB):
                self.sel = (self.sel + (1 if ev.key == pg.K_TAB else -1)) % 4
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.sel = (self.sel + 1) % 4
            elif ev.key in (pg.K_1, pg.K_2, pg.K_3):
                self.sel = ev.key - pg.K_1
            elif ev.key in (pg.K_LEFT, pg.K_a) and self.sel < 3:
                self._cycle(self.sel, -1)
            elif ev.key in (pg.K_RIGHT, pg.K_d) and self.sel < 3:
                self._cycle(self.sel, 1)
            elif ev.key == pg.K_ESCAPE:
                self.scene = "covenant"
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self._begin()

    def update_loadout(self, dt) -> None:
        pass

    def draw_item_block(self, item, x, y, w, enhanced=False, stage_lines=True, size=6.5) -> float:
        """Item details used by loadout, shop, relic and forge screens. Returns new y."""
        from . import moves as M
        from .ui import ecol
        ui = self.ui
        ui.text(fit(ui, item.name, w, size + 1.5), x, y, size + 1.5, ecol(item.primary))
        y += size + 4
        els = "/".join(e.value for e in item.elements)
        cd = M.base_cooldown(item.moveset) * (C.ENHANCED_COOLDOWN if enhanced else 1)
        ui.text(f"{item.form.value}  |  {els}  |  cooldown {cd:.2f}s", x, y, size, C.TEXT)
        y += size + 3
        y = ui.para(item.describe(), x, y, w, size - 0.5, C.TEXT_DIM, line=size + 0.5) + 2
        if stage_lines:
            for k in range(item.stages):
                st = item.stage(k, enhanced)
                lab = "Ward" if st["shape"] == "ward" else "Dmg"
                line = (f"{k + 1}. {st['name']}: {st['windup']:.2f}/"
                        f"{st['active'] if st['shape'] != 'ward' else 0.08:.2f}/"
                        f"{st['recovery']:.2f}s  {lab} {st['power']:.0f}")
                ui.text(fit(ui, line, w, size - 0.5), x, y, size - 0.5, C.TEXT)
                y += size + 1
                y = ui.para(st.get("desc", ""), x + 6, y, w - 6, size - 1.2, C.TEXT_DIM,
                            line=size - 0.2)
        return y

    def draw_preview(self, item, x, y, enhanced=False, size=6.5, label="vs") -> float:
        from .ui import LABEL_COLORS
        ui = self.ui
        prev = damage_preview(item, enhanced)
        ui.text(label, x, y, size, C.TEXT_DIM)
        xx = x + ui.width(label, size) + 4
        for aff in ELEMENTS:
            lab, val = prev[aff]
            ui.glyph(aff, xx + 3, y + size * 0.55, 3)
            txt = f"{lab} {val:.0f}" if lab != "REJECTED" else "REJECT 0"
            ui.text(txt, xx + 8, y, size, LABEL_COLORS.get(lab, C.TEXT))
            xx += 8 + ui.width(txt, size) + 6
        return y + size + 3

    def draw_loadout(self) -> None:
        from .ui import ecol
        ui = self.ui
        self.screen.fill(C.BG)
        info = COVENANT_INFO[self.covenant]
        ui.text(f"Loadout — {info['title']}", 320, 6, 13, ecol(info["element"]), align="center")
        ui.text(info["rule"], 320, 24, 7, C.GOLD, align="center")
        w = 204
        for i in range(3):
            x = 8 + i * (w + 6)
            y = 38
            hot = self.sel == i
            ui.rect(x, y, w, 232, (38, 45, 60) if hot else (28, 33, 44), radius=3)
            ui.rect(x, y, w, 232, C.GOLD if hot else C.WALL_COL, border=1.5 if hot else 1, radius=3)
            title = ["Slot 1  (LMB / J)", "Slot 2  (RMB / K)", "Slot 3  (Q / L)  ENHANCED"][i]
            ui.text(title, x + 6, y + 4, 7.5, C.GOLD if i == 2 else C.TEXT)
            if i == 2:
                ui.text(f"x{C.ENHANCED_POWER} power, x{C.ENHANCED_COOLDOWN:.0f} cooldown; can fuse "
                        "slots 1/2 later", x + 6, y + 14, 5.8, C.GOLD)
            ui.button(x + 6, y + 24, 18, 14, "<", lambda i=i: (setattr(self, "sel", i),
                                                                self._cycle(i, -1)))
            ui.button(x + w - 24, y + 24, 18, 14, ">", lambda i=i: (setattr(self, "sel", i),
                                                                     self._cycle(i, 1)))
            item = self.loadout[i]
            ui.glyph(item.primary, x + w / 2, y + 31, 6)
            yy = self.draw_item_block(item, x + 6, y + 44, w - 12, enhanced=i == 2)
            self.draw_preview(item, x + 6, max(yy + 2, y + 214), enhanced=i == 2, size=6)
        errs = validate_loadout(self.loadout, self.covenant)
        y = 276
        if errs:
            for e in errs[:2]:
                ui.text(e, 320, y, 7.5, C.HOSTILE, align="center")
                y += 10
        else:
            ui.text("Loadout valid. Fusion links, shop and forge come later in the run.", 320, y,
                    7.5, C.PAPER_COL, align="center")
        ui.button(150, 302, 110, 22, "Back", lambda: setattr(self, "scene", "covenant"))
        ui.button(330, 302, 160, 22, "Begin Expedition", self._begin, enabled=not errs,
                  selected=self.sel == 3)
        ui.text("Up/Down/1-3 select slot   Left/Right or < > change ability   ENTER begin   "
                "ESC back", 320, 336, 6.5, C.TEXT_DIM, align="center")

    # ============================================================ play
    def event_play(self, ev) -> None:
        pg, run = self.pg, self.run
        if self.paused:
            self._event_pause(ev)
            return
        phase = run.phase
        if phase in ("reward", "relic", "rank_up", "shop", "forge"):
            getattr(self, f"_event_{phase}")(ev)
            return
        if phase in ("victory", "defeat"):
            return
        if ev.type == pg.MOUSEBUTTONDOWN:
            if ev.button == 1:
                self.pending["press"][0] = True
            elif ev.button == 3:
                self.pending["press"][1] = True
        elif ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_q, pg.K_l):
                self.pending["press"][2] = True
            elif ev.key == pg.K_j:
                self.pending["press"][0] = True
            elif ev.key == pg.K_k:
                self.pending["press"][1] = True
            elif ev.key == pg.K_SPACE:
                self.pending["dash"] = True
            elif ev.key == pg.K_e:
                self.pending["interact"] = True
            elif ev.key == pg.K_ESCAPE:
                self.paused, self.pause_idx = True, 0

    def update_play(self, dt) -> None:
        run = self.run
        for name in self.wr.feed(run.drain_events(), run):
            self.audio.play(name)
        if self.paused:
            return
        if run.phase in ("victory", "defeat"):
            self.result_delay += dt
            if self.result_delay > 1.2:
                self.scene = "results"
            return
        if run.phase in ("shop", "forge", "relic") and run.phase != getattr(self, "_last_phase", None):
            run.message = ""                  # don't show stale text from an earlier screen
        self._last_phase = run.phase
        if run.phase in ("reward", "relic", "rank_up", "shop", "forge"):
            if self.autoplay:
                self._bot_overlay()
            run.update(dt, self.make_input())        # overlays: banners only
            self._clear_pending()
            self.accum = 0.0
            return
        self.disp.shake = self.wr.shake_offset(run.world)
        self.accum += dt
        stepped = False
        while self.accum >= C.SIM_DT:
            inp = self._bot_input() if self.autoplay else self.make_input()
            run.update(C.SIM_DT, inp)
            self.accum -= C.SIM_DT
            if not stepped:
                stepped = True
                self._clear_pending()       # edges consumed by exactly one sim step (R-03)
            if run.phase != "combat" and run.phase not in ("explore", "hub"):
                self.accum = 0.0
                break

    def _bot_input(self):
        from . import autoplay
        return autoplay.bot_input(self.run)

    def _bot_overlay(self) -> None:
        from . import autoplay
        fn = getattr(autoplay, "bot_overlay", None)
        if fn is not None:
            fn(self.run)
        else:
            run = self.run
            if run.phase == "reward":
                run.choose_reward(0) or run.skip_reward()
            elif run.phase == "rank_up":
                run.confirm_rank()
            elif run.phase == "relic":
                run.claim_relic(None)[0] or run.leave_relic()
            else:
                run.close_overlay()

    def _find_target(self):
        run = self.run
        wx, wy = self.disp.screen_to_world(*self.mouse)
        best, bd = None, TARGET_RADIUS
        for e in run.world.enemies:
            if e.hp <= 0 or e.spawn_timer > 0:
                continue
            d = ((e.x - wx) ** 2 + (e.y - 10 - wy) ** 2) ** 0.5
            if d < bd:
                best, bd = e, d
        return best

    def draw_play(self) -> None:
        run, ui = self.run, self.ui
        self.target = self._find_target() if run.phase in ("combat", "explore", "hub") else None
        self.wr.draw_world(run, self.target)
        self.wr.present(self.screen, self.disp)
        self.wr.draw_world_labels(ui, run, self.target)
        self.draw_hud()
        phase = run.phase
        if phase in ("reward", "relic", "rank_up", "shop", "forge"):
            ui.dim(165)
            getattr(self, f"_draw_{phase}")()
        if self.paused:
            self._draw_pause()

    # ------------------------------------------------------------ HUD
    def draw_hud(self) -> None:
        from .ui import ecol
        ui, run = self.ui, self.run
        b, w = run.build, run.world
        p = w.player
        ui.rect(0, 0, 640, 30, (20, 24, 33), alpha=235)
        ui.rect(0, 30, 640, 0.6, C.WALL_TOP)
        # HP / gold / room
        ui.text("HP", 5, 3, 7, C.TEXT)
        ui.bar(19, 4, 100, 6, p.hp / b.max_hp, C.HP_COL)
        ui.text(f"{max(0, p.hp):.0f}/{b.max_hp}", 123, 3, 7, C.TEXT)
        ui.text(f"{b.gold} gold", 5, 12, 7, C.GOLD)
        ui.text(fit(ui, f"{run.spec.label}  ({run.room_index + 1}/{run.total_rooms})", 150, 6.5),
                48, 12.4, 6.5, C.TEXT_DIM)
        extra = f"Stash {len(b.inventory)}/{C.INVENTORY_SIZE}"
        if not b.blessed:
            extra += f"   Fragments {len(b.fragments)}   Relics {len(b.relics_claimed)}"
        ui.text(extra, 5, 21, 6, C.TEXT_DIM)
        # covenant
        info = COVENANT_INFO[b.covenant]
        col = ecol(info["element"])
        ui.glyph(info["element"], 206, 9, 4)
        if b.blessed:
            name = info["ranks"][b.rank][0]
            ui.text(f"{info['title']}  —  Rank {b.rank}: {name}", 214, 3, 7, col)
        else:
            ui.text("The Unblessed  —  no patron; claim relics, absorb fragments", 214, 3, 7, col)
        hud = run.runtime.hud() if run.runtime is not None else {}
        res, val, mx = hud.get("resource", ""), hud.get("value", 0), hud.get("max", 0)
        x = 214
        if res:
            ui.text(f"{res}:", x, 13, 6.5, C.TEXT)
            x += ui.width(f"{res}:", 6.5) + 4
            if mx and mx <= 8:
                for k in range(int(mx)):
                    ui.rect(x + k * 8, 14.5, 6, 5, col if k < val else (40, 46, 58), radius=1)
                x += int(mx) * 8 + 4
            else:
                ui.text(f"{val}" + (f"/{mx}" if mx else ""), x, 13, 6.5, col)
                x += ui.width(f"{val}/{mx}", 6.5) + 6
        win = hud.get("window", 0.0)
        if win > 0:
            ui.text("WINDOW", x, 13, 6.5, C.OPENING_COL)
            ui.bar(x + ui.width("WINDOW", 6.5) + 3, 15, 40, 4, min(1.0, win / 1.0), C.OPENING_COL)
            x += 90
        if hud.get("label"):
            ui.text(fit(ui, hud["label"], 610 - x, 6.5), x, 13, 6.5, C.TEXT_DIM)
        # dash
        dash_ready = p.dash_cd <= 0
        ui.text("Dash", 214, 21, 6.5, C.TEXT if dash_ready else C.TEXT_DIM)
        ui.bar(236, 22.5, 30, 4, 1 - p.dash_cd / C.DASH_COOLDOWN, C.TEXT)
        ui.text("SPACE dash  E interact  ESC pause  F3 hitboxes", 275, 21, 6, C.TEXT_DIM)
        # boss bar
        for e in w.enemies:
            if e.boss and e.spawn_timer <= 0 and e.hp > 0:
                ui.glyph(e.affinity, 194, 39, 4)
                ui.text(f"{e.name}  —  {e.affinity.value}"
                        + (f"   [{e.status}]" if e.status else ""), 202, 34, 7.5, ecol(e.affinity))
                ui.bar(200, 44, 240, 4, e.hp / e.max_hp, C.HP_COL)
                break
        self._draw_slots()
        if self.target is not None:
            self._draw_target(self.target)
        # banners and hints
        y = 56
        for text, life, color in run.banners[-3:]:
            ui.text(text, 320, y, 9, color, align="center")
            y += 13
        if run.phase in ("explore", "hub"):
            obj = w.nearest_interactable()
            if obj is not None:
                ui.text(f"E: interact  —  {obj.label.replace('  [E]', '').replace('  [E] inspect', '')}",
                        320, 262, 8, C.GOLD, align="center")

    def _draw_slots(self) -> None:
        from .ui import ecol
        ui, run = self.ui, self.run
        b, p = run.build, run.world.player
        ch = p.chain
        y, h, wdt = 312, 42, 112
        under = p.y > y - 8 and p.x < 3 * (wdt + 4) + 10
        alpha = 110 if under else 220
        if ch.count and (ch.window > 0 or p.action is not None):
            txt = f"CHAIN x{ch.count}"
            ui.text(txt, 6, 299, 8, C.OPENING_COL)
            if ch.window > 0:
                ui.bar(6 + ui.width(txt, 8) + 4, 302, 40, 4, min(1.0, ch.window / 0.5),
                       C.OPENING_COL)
                nxt = []
                for s, st_i in ch.next_stage.items():
                    if st_i > 0:
                        nm = b.slots[s].item.stage(st_i)["name"]
                        nxt.append(f"{SLOT_KEYS[s]} -> {nm}")
                others = [SLOT_KEYS[i] for i, s in enumerate(b.slots)
                          if s.ready and i not in ch.next_stage]
                if others:
                    nxt.append("switch: " + "/".join(others))
                ui.text("   ".join(nxt), 6 + ui.width(txt, 8) + 50, 300, 7, C.TEXT)
        for i, s in enumerate(b.slots):
            x = 4 + i * (wdt + 4)
            it = s.item
            ui.rect(x, y, wdt, h, (22, 26, 36), alpha=alpha, radius=2)
            if s.cooldown_left > 0:
                frac = s.cooldown_fraction
                ui.rect(x, y + h * (1 - frac), wdt, h * frac, (0, 0, 0), alpha=150)
            border = C.GOLD if s.enhanced else C.WALL_TOP
            if s.penalty_flash > 0:
                border = C.HOSTILE if int(s.penalty_flash * 8) % 2 == 0 else C.REJECT_COL
            elif ch.window > 0 and (ch.next_stage.get(i, 0) > 0 or s.ready) and ch.count:
                border = C.OPENING_COL
            ui.rect(x, y, wdt, h, border, border=1.5 if s.enhanced or s.penalty_flash else 1, radius=2)
            ui.text(SLOT_KEYS[i], x + 3, y + 2, 6, C.TEXT_DIM)
            ui.text(fit(ui, it.name, wdt - 24, 7), x + 20, y + 2, 7, ecol(it.primary))
            for k, el in enumerate(it.elements):
                ui.glyph(el, x + 8 + k * 9, y + 17, 3.2)
            info = f"{it.form.value}"
            if s.enhanced:
                info += "  ENH"
                if s.fusion_donors:
                    info += "  fused " + "+".join(str(d + 1) for d in sorted(s.fusion_donors))
            ui.text(info, x + 8 + len(it.elements) * 9, y + 13, 6, C.TEXT)
            # stage pips
            if it.stages > 1:
                cur = -1
                if p.action is not None and p.action.slot == i:
                    cur = p.action.stage_index
                nxt = ch.next_stage.get(i, 0) if ch.window > 0 else 0
                for k in range(it.stages):
                    colk = C.OPENING_COL if k == cur else (C.TEXT if k == nxt and nxt else (60, 66, 80))
                    ui.rect(x + wdt - 6 - (it.stages - k) * 7, y + 14, 5, 4, colk, radius=1)
            if s.penalty_flash > 0:
                ui.text(f"PENALTY +{reject_penalty(s):.1f}s", x + 4, y + 24, 7, C.HOSTILE)
            elif s.cooldown_left > 0:
                ui.text(f"{s.cooldown_left:.1f}s", x + 4, y + 24, 7, C.TEXT)
            else:
                ui.text("READY", x + 4, y + 24, 7, C.PAPER_COL)
            if p.action is not None and p.action.slot == i:
                a = p.action
                ui.text(f"{a.stage['name']} - {a.phase}", x + 34, y + 25, 6, C.TEXT_DIM)
            ui.text(fit(ui, it.stage(0, s.enhanced)["name"] if it.stages == 1 else
                        f"{it.stages}-stage chain", wdt - 8, 5.8), x + 4, y + 33, 5.8, C.TEXT_DIM)

    def _draw_target(self, e) -> None:
        from .ui import LABEL_COLORS, ecol
        ui, b = self.ui, self.run.build
        p = self.run.world.player
        w, h = 162, 70
        x, y = 640 - w - 4, 50
        def inside(px, py):
            return x - 10 < px < x + w + 10 and y - 30 < py < y + h + 10
        if inside(e.x, e.y) or inside(p.x, p.y):
            x = 4
        ui.panel(x, y, w, h, ecol(e.affinity), alpha=120 if inside(p.x, p.y) else 215)
        ui.glyph(e.affinity, x + 9, y + 8, 4.5)
        ui.text(fit(ui, e.name, w - 26, 7.5), x + 18, y + 3, 7.5, ecol(e.affinity))
        status = "OPEN" if e.opening > 0 else ("GUARD" if e.guard > 0 else (e.status or "-"))
        ui.text(f"{e.affinity.value}  |  {status}", x + 5, y + 14, 6.5,
                C.OPENING_COL if status == "OPEN" else C.TEXT)
        ui.bar(x + 5, y + 23, w - 10, 3.5, e.hp / max(1, e.max_hp), C.HP_COL)
        yy = y + 29
        for i, s in enumerate(b.slots):
            it = s.item
            if not it.offensive:
                ui.text(f"{SLOT_KEYS[i]} {fit(ui, it.base_name, 60, 6.3)}: ward", x + 5, yy, 6.3,
                        C.TEXT_DIM)
                yy += 9
                continue
            pw = it.stage(0, s.enhanced)["power"]
            res = resolve_hit(pw, it.elements, e.affinity, opening=e.opening > 0)
            lab = "REJECT" if res.rejected else res.label
            txt = f"{lab} {res.total:.0f}"
            if res.partially_rejected:
                txt += " (part rejected)"
            ui.text(f"{SLOT_KEYS[i]} {fit(ui, it.base_name, 58, 6.3)}:", x + 5, yy, 6.3, C.TEXT)
            ui.text(txt, x + 76, yy, 6.3, LABEL_COLORS.get(lab, C.TEXT))
            yy += 9
        ce = counter_element(e.affinity)
        ui.text("Counter:", x + 5, yy + 1, 6.5, C.TEXT_DIM)
        ui.glyph(ce, x + 43, yy + 4.5, 3)
        ui.text(f"{ce.value}   (it rejects {rejected_element(e.affinity).value})",
                x + 50, yy + 1, 6.5, ecol(ce))

    # ------------------------------------------------------------ pause
    def _pause_action(self, item: str) -> None:
        if item == "Resume":
            self.paused = False
        elif item == "Restart expedition":
            self.restart()
        elif item == "Screen shake":
            self.wr.shake_enabled = not self.wr.shake_enabled
        elif item == "Audio":
            self.audio.toggle()
        elif item == "Quit to title":
            self.scene, self.run, self.paused = "title", None, False
        else:
            self.running = False

    def _event_pause(self, ev) -> None:
        pg = self.pg
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.pause_idx = (self.pause_idx - 1) % len(PAUSE_ITEMS)
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.pause_idx = (self.pause_idx + 1) % len(PAUSE_ITEMS)
            elif ev.key == pg.K_ESCAPE:
                self.paused = False
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self._pause_action(PAUSE_ITEMS[self.pause_idx])

    def _draw_pause(self) -> None:
        ui = self.ui
        ui.dim(170)
        ui.text("PAUSED", 320, 70, 16, C.GOLD, align="center")
        for i, item in enumerate(PAUSE_ITEMS):
            label = item
            if item == "Screen shake":
                label += ": " + ("On" if self.wr.shake_enabled else "Off")
            elif item == "Audio":
                label += ": " + ("On" if self.audio.enabled else "Off") + \
                    ("" if self.audio.ok else " (unavailable)")
            ui.button(240, 100 + i * 26, 160, 20, label,
                      lambda item=item: self._pause_action(item), selected=i == self.pause_idx)
        ui.text("F3 hitbox overlay   F4 audio", 320, 268, 7, C.TEXT_DIM, align="center")

    # ------------------------------------------------------------ reward
    def _card_x(self, n, i, w=176, gap=10):
        return (640 - n * w - (n - 1) * gap) / 2 + i * (w + gap)

    def _event_reward(self, ev) -> None:
        pg, run = self.pg, self.run
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_1, pg.K_2, pg.K_3):
                run.choose_reward(ev.key - pg.K_1)
            elif ev.key == pg.K_x:
                run.skip_reward()
            elif ev.key == pg.K_ESCAPE:
                self.paused, self.pause_idx = True, 0

    def _draw_reward(self) -> None:
        ui, run = self.ui, self.run
        ui.text("ROOM CLEARED", 320, 60, 15, C.GOLD, align="center")
        ui.text(run.message, 320, 82, 8, C.TEXT, align="center")
        n = len(run.rewards)
        for i, rw in enumerate(run.rewards):
            x = self._card_x(n, i)
            y = 100
            hot = ui.hovered(x, y, 176, 140)
            ui.panel(x, y, 176, 140, C.GOLD if hot else C.WALL_COL)
            ui.text(rw.category.upper(), x + 88, y + 5, 6.5, C.GOLD, align="center")
            ui.text(rw.title(run.build), x + 88, y + 16, 9, C.TEXT, align="center")
            ui.para(rw.description(run.build), x + 8, y + 32, 160, 7, C.TEXT_DIM)
            ui.text(f"[{i + 1}]", x + 88, y + 126, 8, C.GOLD, align="center")
            ui.buttons.append((self.disp.ui_rect(x, y, 176, 140),
                               lambda i=i: run.choose_reward(i), True))
        ui.button(270, 250, 100, 18, "Skip (X)", run.skip_reward, size=7)

    # ------------------------------------------------------------ relic
    def _event_relic(self, ev) -> None:
        pg, run = self.pg, self.run
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_1, pg.K_2, pg.K_3):
                run.claim_relic(ev.key - pg.K_1)
            elif ev.key == pg.K_s:
                run.claim_relic(None)
            elif ev.key in (pg.K_ESCAPE, pg.K_l):
                run.leave_relic()

    def _draw_relic(self) -> None:
        ui, run = self.ui, self.run
        if run.relic is None:
            return
        kind, item = run.relic.payload
        b = run.build
        x, y, w, h = 110, 40, 420, 280
        ui.panel(x, y, w, h, C.UNBLESSED_COL)
        ui.text("RELIC", x + w / 2, y + 5, 7, C.UNBLESSED_COL, align="center")
        ui.text(f"Left by the fallen {kind.title()}", x + w / 2, y + 15, 7, C.TEXT_DIM,
                align="center")
        yy = self.draw_item_block(item, x + 10, y + 28, w - 20, size=7)
        yy = self.draw_preview(item, x + 10, yy + 2, size=7, label="Damage vs")
        yy += 4
        ui.text("Claim it into a slot (the replaced item goes to your stash), stash it, or leave it.",
                x + 10, yy, 6.5, C.TEXT_DIM)
        yy += 12
        bx = x + 10
        reasons = []
        for s in range(3):
            prob = E.relic_problem(b, item, kind, s)
            ui.button(bx, yy, 92, 18, f"Equip slot {s + 1} [{s + 1}]",
                      lambda s=s: run.claim_relic(s), enabled=prob is None, size=6.5)
            if prob:
                reasons.append(f"Slot {s + 1}: {prob}")
            bx += 98
        prob = E.relic_problem(b, item, kind, None)
        ui.button(bx, yy, 60, 18, "Stash [S]", lambda: run.claim_relic(None),
                  enabled=prob is None, size=6.5)
        ui.button(x + w - 70, y + h - 24, 60, 18, "Leave [Esc]", run.leave_relic, size=6.5)
        yy += 24
        for r in reasons[:3]:
            yy = ui.para(r, x + 10, yy, w - 90, 6, C.HOSTILE, line=7.5)
        if run.message and run.message != "Claimed.":
            ui.text(run.message, x + 10, y + h - 20, 6.5, C.GOLD)

    # ------------------------------------------------------------ rank up
    def _event_rank_up(self, ev) -> None:
        pg = self.pg
        if self._do_click(ev):
            return
        if self._key(ev, pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE, pg.K_ESCAPE):
            self.run.confirm_rank()

    def _draw_rank_up(self) -> None:
        from .ui import ecol
        ui, run = self.ui, self.run
        info = COVENANT_INFO[run.build.covenant]
        col = ecol(info["element"])
        rank, name, desc = run.rank_info or (run.build.rank, *info["ranks"][run.build.rank])
        x, y, w, h = 120, 50, 400, 250
        ui.panel(x, y, w, h, col)
        ui.glyph(info["element"], x + w / 2, y + 24, 12)
        ui.text(C.DIVINE_EVOLUTION, x + w / 2, y + 44, 10, C.GOLD, align="center")
        ui.text(f"{info['title']}  —  Rank {rank}: {name}", x + w / 2, y + 62, 9, col, align="center")
        yy = ui.para(desc, x + 20, y + 80, w - 40, 7.5, C.TEXT, line=10)
        yy += 6
        ui.text("Your path so far:", x + 20, yy, 7, C.TEXT_DIM)
        yy += 10
        for r, (rn, _) in enumerate(info["ranks"][:rank + 1]):
            mark = "NEW" if r == rank else "kept"
            ui.text(f"Rank {r}: {rn}  ({mark})", x + 28, yy, 7, C.GOLD if r == rank else C.TEXT)
            yy += 9
        ui.text("Earned by surviving a dungeon milestone. Previous abilities remain.", x + w / 2,
                y + h - 40, 6.5, C.TEXT_DIM, align="center")
        ui.button(x + w / 2 - 60, y + h - 26, 120, 18, "Continue [Enter]", run.confirm_rank, size=7)

    # ------------------------------------------------------------ shop
    def _event_shop(self, ev) -> None:
        pg, run = self.pg, self.run
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            n = max(1, len(run.offers))
            if ev.key in (pg.K_UP, pg.K_w):
                self.shop_sel = (self.shop_sel - 1) % n
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.shop_sel = (self.shop_sel + 1) % n
            elif ev.key in (pg.K_1, pg.K_2, pg.K_3):
                run.buy(self.shop_sel, ev.key - pg.K_1)
            elif ev.key == pg.K_t:
                run.buy(self.shop_sel, None)
            elif ev.key in (pg.K_ESCAPE, pg.K_e):
                run.close_overlay()

    def _offer_problem(self, offer, slot):
        b = self.run.build
        if offer.sold:
            return "Sold."
        if b.gold < offer.price:
            return f"Need {offer.price - b.gold} more gold."
        if slot is None:
            return "Stash is full." if len(b.inventory) >= C.INVENTORY_SIZE else None
        probs = E.placement_problems(b, offer.item, slot)
        return probs[0] if probs else None

    def _draw_shop(self) -> None:
        from .ui import ecol
        ui, run = self.ui, self.run
        b = run.build
        x, y, w, h = 20, 36, 600, 300
        ui.panel(x, y, w, h, C.GOLD)
        ui.text("MERCHANT", x + 8, y + 5, 10, C.GOLD)
        ui.text(f"Gold: {b.gold}", x + w - 8, y + 6, 9, C.GOLD, align="right")
        if b.blessed:
            ui.text(f"Offers follow {COVENANT_INFO[b.covenant]['title']}: "
                    f"{COVENANT_INFO[b.covenant]['rule']}", x + 90, y + 8, 6, C.TEXT_DIM)
        else:
            ui.text("Unblessed: no covenant restrictions.", x + 90, y + 8, 6, C.TEXT_DIM)
        if not run.offers:
            ui.text("Nothing for sale.", x + 10, y + 30, 8, C.TEXT_DIM)
        self.shop_sel = min(self.shop_sel, max(0, len(run.offers) - 1))
        for i, off in enumerate(run.offers):
            ry = y + 22 + i * 44
            sel = i == self.shop_sel
            ui.rect(x + 6, ry, 290, 40, (44, 52, 68) if sel else (30, 35, 47), radius=2)
            ui.rect(x + 6, ry, 290, 40, C.GOLD if sel else C.WALL_COL, border=1, radius=2)
            ui.buttons.append((self.disp.ui_rect(x + 6, ry, 200, 16),
                               lambda i=i: setattr(self, "shop_sel", i), True))
            it = off.item
            ui.glyph(it.primary, x + 14, ry + 7, 3.5)
            name = it.name + ("  (SOLD)" if off.sold else "")
            ui.text(fit(ui, name, 200, 7.5), x + 22, ry + 2, 7.5, ecol(it.primary))
            ui.text(f"{off.price} g", x + 290, ry + 2, 7.5,
                    C.GOLD if b.gold >= off.price else C.HOSTILE, align="right")
            ui.text(f"{it.form.value} | {'/'.join(e.value for e in it.elements)}", x + 22, ry + 12,
                    6, C.TEXT_DIM)
            bx = x + 12
            for s in range(3):
                prob = self._offer_problem(off, s)
                ui.button(bx, ry + 22, 62, 14, f"Slot {s + 1} [{s + 1}]",
                          lambda i=i, s=s: (setattr(self, "shop_sel", i), run.buy(i, s)),
                          enabled=prob is None, size=6)
                bx += 66
            prob = self._offer_problem(off, None)
            ui.button(bx, ry + 22, 70, 14, "To stash [T]",
                      lambda i=i: (setattr(self, "shop_sel", i), run.buy(i, None)),
                      enabled=prob is None, size=6)
        # detail of selected offer
        dx = x + 304
        if run.offers:
            off = run.offers[self.shop_sel]
            yy = self.draw_item_block(off.item, dx, y + 22, 286, size=6.8)
            yy = self.draw_preview(off.item, dx, yy + 2, size=6.5, label="Damage vs")
            yy += 3
            for s in range(3):
                prob = self._offer_problem(off, s)
                cur = b.slots[s].item
                txt = f"Slot {s + 1} (now {cur.base_name}): " + ("OK" if prob is None else prob)
                yy = ui.para(txt, dx, yy, 286, 6, C.PAPER_COL if prob is None else C.HOSTILE,
                             line=7.2)
        # stash
        sy = y + h - 48
        ui.text("Stash:", x + 8, sy, 7, C.TEXT)
        if not b.inventory:
            ui.text("(empty)", x + 44, sy, 7, C.TEXT_DIM)
        for k, it in enumerate(b.inventory):
            ry = sy + 10 + k * 16
            ui.text(fit(ui, it.name, 130, 6.5), x + 12, ry + 2, 6.5, ecol(it.primary))
            bx = x + 150
            for s in range(3):
                prob = E.placement_problems(b, it, s)
                ui.button(bx, ry, 70, 13, f"Equip {s + 1}",
                          lambda k=k, s=s: run.equip_stash(k, s), enabled=not prob, size=6)
                bx += 74
        if run.message:
            ui.text(run.message, x + w / 2, y + h - 12, 7, C.GOLD, align="center")
        ui.button(x + w - 76, y + h - 22, 70, 16, "Leave [Esc]", run.close_overlay, size=7)

    # ------------------------------------------------------------ forge
    def _forge_ops(self):
        return E.forge_options(self.run.build, self.forge_slot)

    def _event_forge(self, ev) -> None:
        pg, run = self.pg, self.run
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            ops = self._forge_ops()
            if ev.key in (pg.K_1, pg.K_2, pg.K_3):
                self.forge_slot, self.forge_sel = ev.key - pg.K_1, 0
            elif ev.key in (pg.K_UP, pg.K_w):
                self.forge_sel = (self.forge_sel - 1) % max(1, len(ops))
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.forge_sel = (self.forge_sel + 1) % max(1, len(ops))
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER) and ops:
                run.forge(ops[self.forge_sel % len(ops)][0])
            elif ev.key in (pg.K_ESCAPE, pg.K_e):
                run.close_overlay()

    def _draw_forge(self) -> None:
        from .ui import ecol
        ui, run = self.ui, self.run
        b = run.build
        x, y, w, h = 20, 36, 600, 300
        ui.panel(x, y, w, h, (255, 140, 60))
        ui.text("FORGE", x + 8, y + 5, 10, (255, 170, 90))
        ui.text(f"Gold: {b.gold}" + ("" if b.blessed else f"   Fragments: {len(b.fragments)}"),
                x + w - 8, y + 6, 9, C.GOLD, align="right")
        for s in range(3):
            it = b.slots[s].item
            ui.button(x + 70 + s * 140, y + 4, 134, 14, fit(ui, f"[{s + 1}] {it.name}", 126, 6.5),
                      lambda s=s: (setattr(self, "forge_slot", s), setattr(self, "forge_sel", 0)),
                      selected=s == self.forge_slot, size=6.5)
        ops = self._forge_ops()
        self.forge_sel = min(self.forge_sel, max(0, len(ops) - 1))
        for k, (op, prob) in enumerate(ops):
            ry = y + 24 + k * 15
            if ry > y + h - 30:
                break
            sel = k == self.forge_sel
            ui.rect(x + 6, ry, 250, 13, (48, 56, 72) if sel else (30, 35, 47), radius=2)
            ui.buttons.append((self.disp.ui_rect(x + 6, ry, 250, 13),
                               lambda k=k: setattr(self, "forge_sel", k), True))
            cost = "fragment" if op.kind == "infuse" else f"{op.cost()} g"
            ui.text(op.label(), x + 10, ry + 2, 6.8, C.TEXT if prob is None else C.TEXT_DIM)
            ui.text(cost, x + 250, ry + 2, 6.8, C.GOLD if prob is None else C.HOSTILE, align="right")
        dx = x + 266
        if ops:
            op, prob = ops[self.forge_sel]
            before = b.slots[op.slot].item
            after = E.forged_item(b, op)
            enh = op.slot == C.ENHANCED_SLOT
            ui.text("Before:", dx, y + 24, 7, C.TEXT_DIM)
            ui.text(fit(ui, before.name, 260, 7.5), dx + 40, y + 24, 7.5, ecol(before.primary))
            self.draw_preview(before, dx, y + 35, enhanced=enh, size=6.5)
            ui.text("After:", dx, y + 50, 7, C.TEXT_DIM)
            ui.text(fit(ui, after.name, 260, 7.5), dx + 40, y + 50, 7.5, ecol(after.primary))
            yy = self.draw_preview(after, dx, y + 61, enhanced=enh, size=6.5)
            st = after.stage(0, enh)
            yy = ui.para(f"First stage: {st['name']} - windup {st['windup']:.2f}s, recovery "
                         f"{st['recovery']:.2f}s, power {st['power']:.0f}, impact "
                         f"{st.get('impact', 0):.0f}", dx, yy + 2, 320, 6.5, C.TEXT, line=8)
            if op.kind == "modify":
                from .moves import MODIFIERS
                desc = MODIFIERS[op.modifier]["desc"] if op.modifier else "Remove the modifier."
                yy = ui.para(desc, dx, yy + 2, 320, 6.5, C.TEXT_DIM, line=8)
            if after.dual:
                yy = ui.para("Dual-element: damage splits evenly between the two elements; "
                             "each half uses its own matchup.", dx, yy + 2, 320, 6.5,
                             C.TEXT_DIM, line=8)
            cost = "1 fragment" if op.kind == "infuse" else f"{op.cost()} gold"
            ui.text(f"Cost: {cost}", dx, yy + 6, 7.5, C.GOLD)
            if prob:
                ui.para(prob, dx, yy + 18, 320, 7, C.HOSTILE)
            ui.button(dx, y + h - 46, 110, 18, "Forge [Enter]", lambda op=op: run.forge(op),
                      enabled=prob is None, size=7.5)
        if run.message:
            ui.text(run.message, x + w / 2, y + h - 12, 7, C.GOLD, align="center")
        ui.button(x + w - 76, y + h - 22, 70, 16, "Leave [Esc]", run.close_overlay, size=7)
        ui.text("1-3 slot   Up/Down option   Enter forge", x + 8, y + h - 14, 6.5, C.TEXT_DIM)

    # ============================================================ results
    def event_results(self, ev) -> None:
        pg = self.pg
        if self._do_click(ev):
            return
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_r:
                self.restart()
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.scene, self.run = "covenant", None
            elif ev.key == pg.K_ESCAPE:
                self.running = False

    def update_results(self, dt) -> None:
        pass

    def draw_results(self) -> None:
        ui, run = self.ui, self.run
        self.wr.draw_world(run)
        self.wr.present(self.screen, self.disp)
        ui.dim(205)
        won = run.phase == "victory"
        b = run.build
        if won:
            title, col = "VICTORY", C.GOLD
            text = C.BLESSED_VICTORY if b.blessed else C.UNBLESSED_VICTORY
        else:
            title, col = "DEFEAT", C.HOSTILE
            text = C.DEFEAT
        ui.text(title, 320, 50, 22, col, align="center")
        ui.text(text, 320, 82, 8, C.TEXT, align="center")
        st = run.stats
        info = COVENANT_INFO[b.covenant]
        if b.blessed:
            path = f"{info['title']}: rank {b.rank} ({info['ranks'][b.rank][0]})"
        else:
            path = (f"The Unblessed: relics claimed {len(b.relics_claimed)} "
                    f"({', '.join(b.relics_claimed) or 'none'}), fragments {len(b.fragments)}")
        lines = [
            path,
            f"Rooms reached: {run.room_index + 1}/{run.total_rooms}    Time: {run.time:.0f}s    "
            f"Gold: {b.gold}",
            f"Foes defeated: {st.get('kills', 0)}    Damage dealt: {st.get('damage_dealt', 0):.0f}"
            f"    Damage taken: {st.get('damage_taken', 0):.0f}",
            f"Crits {st.get('crits', 0)}   Openings {st.get('openings', 0)}   Rejected "
            f"{st.get('rejected', 0)}   Penalties {st.get('penalties', 0)}",
            f"Blocks {st.get('blocks', 0)}   Parries {st.get('parries', 0)}   Dodges "
            f"{st.get('dodges', 0)}   Chains {st.get('chains', 0)} (longest "
            f"{st.get('max_chain', 0)})   Resonances {st.get('resonances', 0)}",
            "Final loadout: " + ", ".join(s.item.name for s in b.slots),
        ]
        for k, ln in enumerate(lines):
            ui.text(ln, 320, 110 + k * 16, 7.5, C.TEXT, align="center")
        ui.button(110, 250, 150, 20, "Restart [R]", self.restart, size=7.5)
        ui.button(270, 250, 150, 20, "New covenant [Enter]",
                  lambda: (setattr(self, "scene", "covenant"), setattr(self, "run", None)), size=7.5)
        ui.button(430, 250, 100, 20, "Quit [Esc]", lambda: setattr(self, "running", False),
                  size=7.5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m prototype", description=C.TITLE)
    parser.add_argument("--seed", type=int, default=None, help="fixed random seed for runs")
    parser.add_argument("--autoplay", action="store_true",
                        help="demo: a scripted pilot plays (not a human playtest)")
    parser.add_argument("--frames", type=int, default=None, help="exit after N frames")
    parser.add_argument("--headless", action="store_true",
                        help="use SDL's dummy video driver (no window)")
    parser.add_argument("--covenant", choices=sorted(COV_BY_NAME), default=None,
                        help="preselect a covenant (with --autoplay: skip the menus)")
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
    if args.covenant:
        app.cov_idx = COVENANTS.index(COV_BY_NAME[args.covenant])
    if args.autoplay:
        app._choose_covenant()
        app.start_run()
    app.loop(max_frames=args.frames)
    return 0


__all__ = ["App", "main", "Form"]
