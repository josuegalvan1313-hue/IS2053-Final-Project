"""Crown of the Three Hands — V1 campaign application (pygame).

Scenes: home, confirm_new, covenant, play, defeat, victory, settings, credits,
training (embeds the V3.1 combat lab). Play overlays: dialogue/choice (the
campaign script), service hut menu, inventory, pause.

Input follows the V3.1 rules: edge presses are stored as pending and consumed
by the first fixed simulation step; held keys come from KEYDOWN/KEYUP; every
overlay open/close clears input so nothing leaks into the world.
"""
from __future__ import annotations

import math
import os
import sys

from . import config as C
from . import content, game, gear
from . import item_icons
from . import music
from . import player_text as PT
from .player_text import t as T
from .campaign import Campaign
from .game import GameState
from .sim import Command

HITSTOP = {"hit": 0.035, "heavy_hit": 0.06, "parry": 0.07, "guard_break": 0.08, "ko": 0.10}
HOME_ITEMS = ("New Game", "Continue", "Training", "Settings", "Credits", "Quit")
# Display labels for HOME_ITEMS; the identities above stay what event_home compares.
HOME_LABEL_KEYS = {"New Game": "new_game", "Continue": "continue", "Training": "training",
                   "Settings": "settings", "Credits": "credits", "Quit": "quit"}

# --- presentation: scene cross-fade and eased menu selection ---------------
XFADE_S = 0.18        # cross-fade between scenes
DEFER_S = 0.20        # fade to black before handing off to the combat lab
LABIN_S = 0.35        # fade the combat lab up from black once it owns the display
COUNT_N = 3           # countdown before training begins
COUNT_S = 0.65        # seconds per count
SEL_EASE = 20.0       # menu selector approach rate (per second)
SEL_SNAP = 2.5        # jump rather than slide across a list wrap-around
DLG_CPS = 42.0        # dialogue characters revealed per second
DLG_PUNCT = 0.14      # extra pause after . ! ? : or ;
MENU_IN_S = 0.20      # inventory / hut menu open animation
MENU_RISE = 18.0      # layout units the panel rises while fading in
ROUTE_ORDER = ("kharos", "veyra", "syth", "unblessed")
# Covenant cards, taglines and rank text come from content/player_text.json (PKG-004).

# Credits shown under the story's own credit lines (content/story.json is
# left alone). Third-party authors and terms, and the original starter art, are
# all listed in prototype_v3/LICENSES.md.
CREDITS_NOTES = (
    "Art and audio integration: Chris Martinez (Acor1n / Kurusu) brought in the dungeon "
    "tiles and decorations, animated torches, item and weapon icons, the soundtrack and "
    "the music settings, after his earlier UI polish, aiming, healing and training work.",
    "Third-party assets: item and weapon icons by Glionox (Items pack x16); dungeon tiles, "
    "decorations and fire by CraftPix / Free Game Assets (Free 2D Top Down Pixel Dungeon "
    "Asset Pack); music by Marllon Silva (xDeviruchi), from 16 bit Fantasy & Adventure.",
    "Original art: original 16x16 pixel sprites, tiles, hut markers and 128x72 service "
    "backdrops drawn programmatically by ChatGPT (assets/pixels.json); see "
    "prototype_v3/LICENSES.md and ART_V1.md.",
    "Combat engine: V3.1 fixed-step simulation (Claude, reviewed by ChatGPT). "
    "Campaign implementation V1: Claude. Story, campaign data, equipment design "
    "and guardian profiles: ChatGPT with owner direction.",
    "Licenses: authors, sources and terms of the third-party assets, and the provenance of "
    "the original starter art, are in prototype_v3/LICENSES.md.",
)
CREDITS_BOTTOM = 330      # the notes must end above the "back" hint at y=340


class CampaignApp:
    def __init__(self, seed: int | None = None, headless: bool = False):
        import pygame
        self.pg = pygame
        pygame.display.init()
        pygame.font.init()
        dummy = os.environ.get("SDL_VIDEODRIVER") == "dummy"
        self.screen = pygame.display.set_mode((C.WINDOW_W, C.WINDOW_H),
                                              0 if dummy else pygame.RESIZABLE)
        pygame.display.set_caption("Crown of the Three Hands")
        from .campaign_render import CampaignRenderer
        from .sprite_assets import AssetPack
        from .ui import UI, Display
        self.disp = Display(*self.screen.get_size())
        self.ui = UI(self.screen, self.disp)
        self.assets = AssetPack()
        self.renderer = CampaignRenderer(self.assets)
        self.world_surf = None
        self.clock = pygame.time.Clock()
        self.seed = seed
        self.settings = game.read_settings()
        self.renderer.debug = bool(self.settings.get("hitboxes"))
        self.renderer.shake_enabled = bool(self.settings.get("shake", True))
        music.start(bool(self.settings.get("music", True)),
                    int(self.settings.get("music_volume", music.DEFAULT_VOLUME)))
        self.scene = "home"
        self.sel = 0
        self._sel_f = 0.0          # eased selection index (sliding highlight)
        self._fade_surf = None     # previous frame, cross-faded out
        self._fade_t = 0.0
        self._defer = None         # [fn, total, remaining]: fade out, then fn()
        self._lab_in = 0.0         # remaining fade-in once the lab has the display
        self._count = None         # [fn, step, remaining]: 3-2-1, then fn()
        self._dlg_t = 0.0          # seconds the current dialogue line has been revealing
        self._dlg_key = None       # identity of that line, so a new one restarts
        self._menu_t = 0.0         # time since an overlay menu opened
        self._instant = os.environ.get("SDL_VIDEODRIVER") == "dummy"
        self.running = True
        self.mouse = (0, 0)
        self.camp: Campaign | None = None
        self.lab = None
        self.message = ""
        self.overlay = None          # None | "pause" | "menu" | "inventory"
        self.menu = None
        self.dlg_idx = 0
        self.accum = 0.0
        self.hitstop = 0.0
        self.cam = (0.0, 0.0)
        self.clear_input()
        self.refresh_save_status()

    # ------------------------------------------------------------ save helpers
    def refresh_save_status(self) -> None:
        st, status = game.read_save()
        self.save_status = status
        self.continue_ok = status == "ok" and not st.completed

    def saver(self, state: GameState) -> None:
        try:
            game.write_save(state)
        except OSError as e:
            print(f"save failed: {e}", file=sys.stderr)     # diagnostics stay in the log
            if self.camp is not None:
                self.camp.toast(T("home.save_failed"))

    def clear_input(self) -> None:
        self.keys_down: set = set()
        self.guard_mouse = False
        self.pending = dict(attack=False, q=False, e=False, rock=False, dash=False,
                            guard_tap=False)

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

    def current_music(self) -> str:
        """Which song suits what is happening on screen right now."""
        if self.scene == "training":
            return "training"
        # The end screens are their own scenes, not "play", so they are named
        # here before everything else falls back to the menu theme.
        if self.scene == "victory":
            return "victory"
        if self.scene == "defeat":
            return "defeat"
        if self.scene == "credits":
            return "credits"
        if self.scene != "play" or self.camp is None:
            return "menu"
        mode = self.camp.mode
        if mode == "victory":
            return "victory"
        if mode == "defeat":
            return "defeat"
        if self.menu is not None and self.menu.get("hut") is not None:
            return "shop"
        if mode == "encounter":
            # The sanctum is the god fight at the end of the run; it gets its
            # own theme. Every other fight picks one of the battle themes.
            return "final" if self.camp.map.get("kind") == "divine" else "battle"
        if self.camp.state.floor < 0:
            return "hub"
        return "explore"

    def frame(self, dt: float, events) -> None:
        pg = self.pg
        music.play(self.current_music())
        if self.scene == "training":
            self.lab.frame(dt, events)
            if self._lab_in > 0.0:
                self._lab_in = max(0.0, self._lab_in - dt)
                surf = pg.display.get_surface()
                alpha = int(255 * (self._lab_in / LABIN_S))
                if surf is not None and alpha > 0:
                    ov = pg.Surface(surf.get_size(), pg.SRCALPHA)
                    ov.fill((0, 0, 0, alpha))
                    surf.blit(ov, (0, 0))
                    pg.display.flip()
            if not self.lab.running:
                self.lab = None
                self.screen = pg.display.get_surface()
                self.scene = "home"
                self.clear_input()
                self._begin_fade()
            return
        if self._defer is not None:
            self._tick_defer(dt, events)
            return
        if self._count is not None:
            self._tick_count(dt, events)
            return
        self.mouse = pg.mouse.get_pos()
        scene0 = self.scene
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.screen = pg.display.set_mode((ev.w, ev.h), pg.RESIZABLE)
                self.disp.resize(ev.w, ev.h)
                continue
            if ev.type == getattr(pg, "WINDOWFOCUSLOST", -1):
                self.clear_input()
                continue
            if ev.type == pg.MOUSEMOTION:
                self.mouse = ev.pos
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F3:
                self.renderer.debug = not self.renderer.debug
                continue
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F5:
                self.settings["hitstop"] = not self.settings.get("hitstop", True)
                self.hitstop = 0.0
                continue
            getattr(self, f"event_{self.scene}")(ev)
        upd = getattr(self, f"update_{self.scene}", None)
        if upd:
            upd(dt)
        if self.scene != scene0:
            self._begin_fade()
        self._ease_sel(dt)
        self._dlg_t += dt
        self._menu_t += dt
        self.draw()
        self._draw_fade(dt)
        pg.display.flip()

    # ------------------------------------------------------------ presentation
    def _begin_fade(self) -> None:
        """Keep the frame still on screen so the next scene can fade in over it."""
        self._sel_f = float(self.sel)
        if self._instant or self.screen is None:
            return
        try:
            self._fade_surf = self.screen.copy()
        except Exception:
            self._fade_surf = None
            return
        self._fade_t = XFADE_S

    def _draw_fade(self, dt: float) -> None:
        if self._fade_t <= 0.0 or self._fade_surf is None:
            return
        self._fade_t = max(0.0, self._fade_t - dt)
        alpha = int(255 * (self._fade_t / XFADE_S))
        if alpha <= 0:
            self._fade_surf = None
            return
        self._fade_surf.set_alpha(alpha)
        self.screen.blit(self._fade_surf, (0, 0))

    def _dlg_shown(self, text: str) -> int:
        """Characters of `text` revealed so far, pausing a beat on punctuation."""
        budget = self._dlg_t * DLG_CPS
        for i, ch in enumerate(text):
            if budget < 1.0:
                return i
            budget -= 1.0
            if ch in ".!?:;":
                budget -= DLG_PUNCT * DLG_CPS
        return len(text)

    def _dlg_begin(self, key) -> None:
        """Restart the reveal when the displayed line changes."""
        if key != self._dlg_key:
            self._dlg_key = key
            self._dlg_t = 0.0

    def _ease_sel(self, dt: float) -> None:
        """Slide the menu highlight toward the selected row."""
        if abs(self.sel - self._sel_f) > SEL_SNAP:
            self._sel_f = float(self.sel)
        else:
            self._sel_f += (self.sel - self._sel_f) * (1.0 - math.exp(-SEL_EASE * dt))

    def defer(self, fn, dur: float = DEFER_S) -> None:
        """Fade to black, then run `fn`. Runs immediately when headless."""
        if self._instant:
            fn()
        else:
            self._defer = [fn, dur, dur]

    def countdown(self, fn, n: int = COUNT_N, step: float = COUNT_S) -> None:
        """Count n..1 on a black screen, then run `fn`. Immediate when headless."""
        if self._instant:
            fn()
        else:
            self._count = [fn, step, n * step]

    def _tick_count(self, dt: float, events) -> None:
        pg = self.pg
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.screen = pg.display.set_mode((ev.w, ev.h), pg.RESIZABLE)
                self.disp.resize(ev.w, ev.h)
        fn, step, left = self._count
        left = max(0.0, left - dt)
        self._count[2] = left
        n = max(1, math.ceil(left / step))
        frac = 1.0 - (left % step) / step        # 0 at the start of a count, 1 at its end
        self.screen.fill((0, 0, 0))
        self.ui.begin(self.screen, self.mouse)
        self.ui.text("TRAINING", 320, 128, 11, C.TEXT_DIM, align="center", shadow=False)
        self.ui.text(str(n), 320, 190, 34 + 10 * (1.0 - frac), C.GOLD,
                     align="center", valign="middle", shadow=False)
        pg.display.flip()
        if left <= 0.0:
            self._count = None
            fn()

    def _tick_defer(self, dt: float, events) -> None:
        pg = self.pg
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.screen = pg.display.set_mode((ev.w, ev.h), pg.RESIZABLE)
                self.disp.resize(ev.w, ev.h)
        fn, total, left = self._defer
        left = max(0.0, left - dt)
        self._defer[2] = left
        self.draw()
        ov = pg.Surface(self.screen.get_size(), pg.SRCALPHA)
        ov.fill((0, 0, 0, max(0, min(255, int(255 * (1.0 - left / total))))))
        self.screen.blit(ov, (0, 0))
        pg.display.flip()
        if left <= 0.0:
            self._defer = None
            fn()

    # ------------------------------------------------------------ generic menu input
    def _menu_nav(self, ev, n: int) -> int | None:
        """Up/Down/Enter navigation + mouse; returns the chosen index or None."""
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.sel = (self.sel - 1) % n
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.sel = (self.sel + 1) % n
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                return self.sel
        elif ev.type == pg.MOUSEMOTION:
            act = self.ui.click(ev.pos)
            if isinstance(act, int) and 0 <= act < n:
                self.sel = act          # highlight follows the cursor
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
            act = self.ui.click(ev.pos)
            if isinstance(act, int):
                self.sel = act
                return act
            if isinstance(act, tuple) and act and act[0] == "pick":
                return act[1]
        return None

    # ------------------------------------------------------------ home
    def event_home(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
            self.running = False
            return
        i = self._menu_nav(ev, len(HOME_ITEMS))
        if i is None:
            return
        item = HOME_ITEMS[i]
        if item == "New Game":
            self.sel = 1
            self.scene = "confirm_new" if self.save_status != "missing" else "covenant"
            if self.scene == "covenant":
                self.sel = 0
        elif item == "Continue":
            if self.save_status == "corrupt":
                path = game.backup_corrupt_save()
                self.message = T("home.corrupt_success", path=path)
                self.refresh_save_status()
            elif self.continue_ok:
                st, _ = game.read_save()
                self.start_campaign(Campaign(st, saver=self.saver))
        elif item == "Training":
            def open_lab() -> None:
                from .app import App
                self.lab = App(seed=self.seed or 0)
                self.scene = "training"
                self._lab_in = 0.0 if self._instant else LABIN_S
            self.defer(open_lab)
        elif item in ("Settings", "Credits"):
            self.scene, self.sel = item.lower(), 0
        else:
            self.running = False

    def event_confirm_new(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
            self.scene, self.sel = "home", 0
            return
        i = self._menu_nav(ev, 2)
        if i == 0:
            self.scene, self.sel = "covenant", 0
        elif i == 1:
            self.scene, self.sel = "home", 0

    def event_covenant(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
            self.scene, self.sel = "home", 0
            return
        if ev.type == pg.KEYDOWN and ev.key in (pg.K_LEFT, pg.K_a):
            self.sel = (self.sel - 1) % 4
            return
        if ev.type == pg.KEYDOWN and ev.key in (pg.K_RIGHT, pg.K_d):
            self.sel = (self.sel + 1) % 4
            return
        i = self._menu_nav(ev, 4)
        if i is not None:
            self.new_game(ROUTE_ORDER[i])

    def new_game(self, route: str) -> None:
        game.delete_save()
        st = GameState.new(route, self.seed)
        camp = Campaign(st, saver=self.saver)
        story = content.story()
        r = story["routes"][route]
        speaker = "The Archivist" if route == "unblessed" else r["name"].split(" ")[0]
        camp.script[0:0] = [("say", content.pages(story["intro"])),
                            ("say", content.pages([r["choose"]], speaker))]
        camp.script.append(("choice", T("dialogue.tutorial_offer"),
                            [(T("dialogue.tutorial_begin"), camp.start_tutorial),
                             (T("dialogue.tutorial_skip"), lambda: None)]))
        self.start_campaign(camp)

    def start_campaign(self, camp: Campaign) -> None:
        self.camp = camp
        self.scene = "play"
        self.overlay = None
        self.dlg_idx = 0
        self.sel = 0
        self.renderer.reset()
        self.clear_input()
        self.accum = 0.0
        self.refresh_save_status()

    # ------------------------------------------------------------ settings / credits
    def setting_rows(self):
        s = self.settings
        # (label, settings key, kind). "toggle" is on/off, "slider" is 0-100.
        return [("Music", "music", "toggle"),
                ("Music volume", "music_volume", "slider"),
                (T("settings.hitstop"), "hitstop", "toggle"),
                (T("settings.shake"), "shake", "toggle"),
                (T("settings.hitboxes"), "hitboxes", "toggle")]

    def event_settings(self, ev) -> None:
        pg = self.pg
        rows = self.setting_rows()
        if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
            self._leave_settings()
            return
        # Left and Right move whichever slider is highlighted.
        if ev.type == pg.KEYDOWN and ev.key in (pg.K_LEFT, pg.K_a, pg.K_RIGHT, pg.K_d):
            if self.sel < len(rows) and rows[self.sel][2] == "slider":
                key = rows[self.sel][1]
                step = -5 if ev.key in (pg.K_LEFT, pg.K_a) else 5
                level = int(self.settings.get(key, music.DEFAULT_VOLUME)) + step
                level = max(0, min(100, level))
                self.settings[key] = level
                music.set_volume(level)
                game.write_settings(self.settings)
            return
        i = self._menu_nav(ev, len(rows) + 1)
        if i is None:
            return
        if i == len(rows):
            self._leave_settings()
            return
        key, kind = rows[i][1], rows[i][2]
        if kind == "slider":
            return                      # a slider is changed with Left/Right
        self.settings[key] = not self.settings.get(key, True)
        if key == "music":
            music.set_enabled(self.settings[key])
        self.renderer.debug = bool(self.settings.get("hitboxes"))
        self.renderer.shake_enabled = bool(self.settings.get("shake", True))
        game.write_settings(self.settings)

    def _leave_settings(self) -> None:
        game.write_settings(self.settings)
        self.scene, self.sel = ("play" if self.camp is not None and self.overlay == "pause"
                                else "home"), 0

    def event_credits(self, ev) -> None:
        pg = self.pg
        if (ev.type == pg.KEYDOWN and ev.key in (pg.K_ESCAPE, pg.K_RETURN)) or \
                (ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1):
            self.scene, self.sel = "home", 0

    # ------------------------------------------------------------ defeat / victory
    def event_defeat(self, ev) -> None:
        i = self._menu_nav(ev, 2)
        if i == 0 and self.camp.checkpoint is not None:
            st = GameState.from_dict(self.camp.checkpoint)
            self.start_campaign(Campaign(st, saver=self.saver))
        elif i is not None:
            self.camp = None
            self.scene, self.sel = "home", 0
            self.refresh_save_status()

    def event_victory(self, ev) -> None:
        i = self._menu_nav(ev, 2)
        if i == 0:
            self.scene, self.sel = "credits", 0
            self.camp = None
        elif i == 1:
            self.scene, self.sel = "home", 0
            self.camp = None
        if i is not None:
            self.refresh_save_status()

    # ------------------------------------------------------------ play: events
    def event_play(self, ev) -> None:
        pg = self.pg
        c = self.camp
        if self.overlay == "pause":
            return self._event_pause(ev)
        if self.overlay in ("menu", "inventory"):
            return self._event_menu(ev)
        if c.busy:
            return self._event_script(ev)
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_ESCAPE:
                self.overlay, self.sel = "pause", 0
                self.clear_input()
                return
            if ev.key == pg.K_TAB:
                self.open_menu("inventory")
                return
            if ev.key == pg.K_f:
                hut = c.interact()
                if hut is not None:
                    self.open_menu(hut["type"], hut)
                self.clear_input()
                return
            if c.tutorial is not None and ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                c.tutorial_ack()
                return
            if c.tutorial is not None and ev.key == pg.K_BACKSPACE:
                c.end_tutorial()
                return
            self.keys_down.add(ev.key)
            if ev.key == pg.K_q:
                self.pending["q"] = True
            elif ev.key == pg.K_e:
                self.pending["e"] = True
            elif ev.key == pg.K_SPACE:
                self.pending["dash"] = True
            elif ev.key == pg.K_j:
                self.pending["attack"] = True
            elif ev.key in (pg.K_LSHIFT, pg.K_RSHIFT, pg.K_k):
                if c.player.loadout.can_guard:     # alternate guard keys: shields only
                    self.pending["guard_tap"] = True
        elif ev.type == pg.KEYUP:
            self.keys_down.discard(ev.key)
        elif ev.type == pg.MOUSEBUTTONDOWN:
            if ev.button == 1:
                self.pending["attack"] = True
            elif ev.button == 3:
                if c.player.loadout.can_guard:
                    self.guard_mouse = True
                    self.pending["guard_tap"] = True
                else:
                    self.pending["rock"] = True       # wall / slingshot: one activation
        elif ev.type == pg.MOUSEBUTTONUP and ev.button == 3:
            self.guard_mouse = False

    def _event_script(self, ev) -> None:
        pg = self.pg
        c = self.camp
        entry = c.script[0]
        if entry[0] == "say":
            adv = (ev.type == pg.KEYDOWN and ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE,
                                                       pg.K_f)) or \
                  (ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1)
            if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
                c.script.pop(0)
                self.dlg_idx = 0
                self.sel = 0
                self.clear_input()
            elif adv:
                speaker, text = entry[1][min(self.dlg_idx, len(entry[1]) - 1)]
                if self._dlg_shown(text) < len(text):
                    self._dlg_t = 1e6          # first press completes the line
                    return
                self.dlg_idx += 1
                if self.dlg_idx >= len(entry[1]):
                    c.script.pop(0)
                    self.dlg_idx = 0
                    self.sel = 0
                    self.clear_input()
        elif entry[0] == "choice":
            i = self._menu_nav(ev, len(entry[2]))
            if i is not None:
                c.script.pop(0)
                self.sel = 0
                self.clear_input()
                entry[2][i][1]()

    def pause_entries(self):
        """[(action id, display label)]; the id, not the label, picks the action."""
        on = "On" if self.settings.get("hitstop", True) else "Off"
        combat = self.camp is not None and self.camp.mode == "encounter"
        return [("resume", T("pause.resume")), ("inventory", T("pause.inventory")),
                ("settings", T("pause.settings")), ("hitstop", T("pause.hitstop", state=on)),
                ("home", T("pause.combat_return" if combat else "pause.safe_return")),
                ("quit", T("pause.quit"))]

    def pause_items(self):
        return [label for _, label in self.pause_entries()]

    def _event_pause(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN and ev.key == pg.K_ESCAPE:
            self.overlay = None
            self.clear_input()
            return
        items = self.pause_entries()
        i = self._menu_nav(ev, len(items))
        if i is None:
            return
        it = items[i][0]
        if it == "resume":
            self.overlay = None
        elif it == "inventory":
            self.open_menu("inventory")
        elif it == "settings":
            self.scene, self.sel = "settings", 0
        elif it == "hitstop":
            self.settings["hitstop"] = not self.settings.get("hitstop", True)
            game.write_settings(self.settings)
        else:
            if self.camp.mode == "explore" and not self.camp.busy:
                self.camp.safe_pos = (self.camp.player.x, self.camp.player.y)
                self.camp.save()
            # during an encounter nothing is saved: the last safe checkpoint is kept
            self.camp = None
            self.overlay = None
            self.refresh_save_status()
            if it == "quit":
                self.running = False
            else:
                self.scene, self.sel = "home", 0
        self.clear_input()

    # ------------------------------------------------------------ menus (huts / inventory)
    def open_menu(self, kind: str, hut: dict | None = None) -> None:
        self.overlay = "inventory" if kind == "inventory" else "menu"
        self.menu = dict(kind=kind, hut=hut, sel=0, act=0, confirm=None, msg="")
        self._menu_t = 0.0
        self.clear_input()

    def menu_entries(self) -> list[dict]:
        """Rows of the open hut or inventory menu.

        Each row: label, right (status), icon, detail (description), stats,
        extra (further lines), actions [(label, fn, confirm)]. `confirm` is
        False or the confirmation question to ask first.
        """
        c, s = self.camp, self.camp.state
        kind = self.menu["kind"]
        safe = c.mode == "explore"
        eq = s.equipped
        out = []

        def tx(fn, good_line=None):
            def run():
                ok, msg = fn()
                if ok:
                    c.refresh_loadout()
                    c.save()
                    if good_line:
                        msg = f"{msg}  {good_line}"
                self.menu["msg"] = msg
            return run

        def item_row(iid, label, right, acts):
            it = PT.item_text(iid, s.runes.get(iid) if iid in s.owned else None)
            return dict(label=label, right=right, icon=iid, detail=it["description"],
                        stats=it["stats"],
                        extra=([it["rune"]] if it["rune"] else []) + it["glossary"],
                        actions=acts)
        npc = content.story()["npc_dialogue"]
        shop = content.campaign()["shop"]
        if kind == "store":
            for it in s.store_stock():
                iid = it["id"]
                owned = iid in s.owned
                acts = [] if owned else [(T("store.buy"), tx(
                    lambda i=iid: s.buy_item(i), npc["merchant"]["purchase"][0]),
                    T("confirm.buy", item=it["name"], price=it["price"]))]
                if owned and eq[gear.item_slot(iid)] != iid:
                    acts.append((T("store.equip"), tx(lambda i=iid: s.equip_item(i)), False))
                right = T("store.equipped") if eq.get(gear.item_slot(iid)) == iid else \
                    T("store.owned") if owned else T("store.price", price=it["price"])
                out.append(item_row(iid, it["name"], right, acts))
            tonic = PT.item_text("tonic")
            bought = s.tonics.get(s.map_id, 0)
            out.append(dict(label="Healing Tonic", right=T("store.price", price=shop["heal_price"]),
                            icon="tonic", detail=tonic["description"], stats=tonic["stats"],
                            extra=[PT.data()["tonic_secondary"],
                                   T("store.tonic_availability", price=shop["heal_price"],
                                     purchased=bought, limit=game.MAX_TONICS_PER_MAP,
                                     carried=s.carried_tonics)],
                            actions=[(T("store.buy"), tx(s.buy_tonic),
                                      T("confirm.buy", item="Healing Tonic",
                                        price=shop["heal_price"]))]))
            rest = PT.item_text("rest")
            used = s.map_id in s.rested
            out.append(dict(label=T("store.rest_label"),
                            right=T("store.price", price=shop["rest_price"]),
                            detail=rest["description"], stats=rest["stats"],
                            extra=[T("store.rest_used" if used else "store.rest_available")],
                            actions=[("Rest", tx(c.rest),
                                      T("confirm.rest", price=shop["rest_price"]))]))
        elif kind == "workshop":
            for iid in s.owned:
                for r in s.rune_options(iid):
                    cur = s.runes.get(iid)
                    has = cur == r["id"]
                    rt = PT.rune_text(r["id"])
                    extra = []
                    ask = T("confirm.inscribe", rune=r["name"], price=r["cost"])
                    if cur and not has:
                        extra.append(T("workshop.replace", rune=gear.RUNES[cur]["name"]))
                        ask += " " + T("confirm.replace", rune=gear.RUNES[cur]["name"])
                    extra.append(PT.data()["workshop_footer"])
                    out.append(dict(label=f"{gear.item_name(iid)}: {r['name']}",
                                    icon=r["id"],
                                    right=T("workshop.installed") if has else
                                    T("library.price", price=r["cost"]),
                                    detail=rt["description"], stats=rt["stats"], extra=extra,
                                    actions=[] if has else [(T("workshop.inscribe"), tx(
                                        lambda i=iid, rr=r["id"]: s.install_rune(i, rr),
                                        npc["smith"]["upgrade"][0]), ask)]))
            if not out:
                out.append(dict(label="No eligible items", right="",
                                detail=T("workshop.none"), actions=[]))
        elif kind == "library":
            stock = list(s.library_stock())
            if "echo_tome" in s.learned:
                stock.append(dict(id="echo_tome", name=gear.ECHO_NECRO.name, price=0))
            for sp in stock:
                sid = sp["id"]
                learned = sid in s.learned
                acts = []
                if not learned:
                    acts.append((T("library.learn"), tx(lambda i=sid: s.learn_spell(i),
                                                        npc["librarian"]["learn"][0]),
                                 T("confirm.learn", spell=sp["name"], price=sp["price"])))
                else:
                    for slot in ("q", "e"):
                        if eq[slot] != sid:
                            acts.append((T(f"library.equip_{slot}"),
                                         tx(lambda i=sid, sl=slot: s.equip_spell(sl, i)), False))
                right = T("library.equipped_q") if eq["q"] == sid else \
                    T("library.equipped_e") if eq["e"] == sid else \
                    T("library.learned") if learned else T("library.price", price=sp["price"])
                out.append(item_row(sid, sp["name"], right, acts))
        else:   # inventory
            for iid in s.owned:
                slot = gear.item_slot(iid)
                acts = [(T("inventory.equip"), tx(lambda i=iid: s.equip_item(i)), False)] \
                    if safe and eq[slot] != iid else []
                status = T("inventory.equipped") if eq[slot] == iid else T("inventory.unequipped")
                out.append(item_row(iid, gear.item_name(iid),
                                    f"{status} · {PT.category(iid)}", acts))
            if s.carried_tonics > 0:
                tonic = PT.item_text("tonic")
                out.append(dict(label="Healing Tonic", icon="tonic",
                                right=T("inventory.carried", count=s.carried_tonics),
                                detail=tonic["description"],
                                extra=[PT.data()["tonic_secondary"]],
                                actions=[(T("inventory.use"), tx(c.use_tonic), False)]))
            for sid in s.learned:
                acts = [] if not safe else [
                    (T(f"inventory.equip_{sl}"), tx(lambda i=sid, sl=sl: s.equip_spell(sl, i)),
                     False) for sl in ("q", "e") if eq[sl] != sid]
                status = (T("inventory.spell_q") if eq["q"] == sid else
                          T("inventory.spell_e") if eq["e"] == sid else
                          T("inventory.spell_unbound"))
                out.append(item_row(sid, gear.SPELLS[sid].name,
                                    f"{status} · {PT.category(sid)}", acts))
        return out

    def _event_menu(self, ev) -> None:
        pg = self.pg
        m = self.menu
        entries = self.menu_entries()
        n = max(1, len(entries))
        m["sel"] = min(m["sel"], n - 1)
        cur = entries[m["sel"]] if entries else None
        acts = cur["actions"] if cur else []
        choice = None
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_ESCAPE or (ev.key == pg.K_TAB and self.overlay == "inventory"):
                if m["confirm"]:
                    m["confirm"] = None
                else:
                    self.close_menu()
                return
            if m["confirm"] and ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_y):
                fn = m["confirm"][1]
                m["confirm"] = None
                fn()
                return
            if m["confirm"]:
                return
            if ev.key in (pg.K_UP, pg.K_w):
                m["sel"], m["act"] = (m["sel"] - 1) % n, 0
            elif ev.key in (pg.K_DOWN, pg.K_s):
                m["sel"], m["act"] = (m["sel"] + 1) % n, 0
            elif ev.key in (pg.K_LEFT, pg.K_a) and acts:
                m["act"] = (m["act"] - 1) % len(acts)
            elif ev.key in (pg.K_RIGHT, pg.K_d) and acts:
                m["act"] = (m["act"] + 1) % len(acts)
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE) and acts:
                choice = acts[min(m["act"], len(acts) - 1)]
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
            act = self.ui.click(ev.pos)
            if act == "close":
                self.close_menu()
            elif act == "confirm_yes" and m["confirm"]:
                fn = m["confirm"][1]
                m["confirm"] = None
                fn()
            elif act == "confirm_no":
                m["confirm"] = None
            elif isinstance(act, tuple) and act[0] == "entry" and not m["confirm"]:
                m["sel"], m["act"] = act[1], 0
            elif isinstance(act, tuple) and act[0] == "action" and not m["confirm"]:
                choice = acts[act[1]] if act[1] < len(acts) else None
        if choice is not None:
            label, fn, confirm = choice
            if confirm:
                m["confirm"] = (confirm if isinstance(confirm, str) else
                                f"{label}: {cur['label']} ({cur['right']})?", fn)
            else:
                fn()

    def close_menu(self) -> None:
        self.overlay = None
        self.menu = None
        self.clear_input()

    # ------------------------------------------------------------ play: update
    def human_command(self) -> Command:
        pg = self.pg
        k = self.keys_down
        mx = (pg.K_d in k or pg.K_RIGHT in k) - (pg.K_a in k or pg.K_LEFT in k)
        my = (pg.K_s in k or pg.K_DOWN in k) - (pg.K_w in k or pg.K_UP in k)
        p = self.pending
        can_guard = self.camp.player.loadout.can_guard
        held = can_guard and (self.guard_mouse or any(
            key in k for key in (pg.K_LSHIFT, pg.K_RSHIFT, pg.K_k)))
        return Command(move=(float(mx), float(my)), aim=self.disp.aim_point(*self.mouse),
                       attack=p["attack"], guard=held or (can_guard and p["guard_tap"]),
                       spell=(p["q"], p["e"], p["rock"]), dash=p["dash"])

    def update_play(self, dt: float) -> None:
        c = self.camp
        if c is None:
            return
        self.renderer.update(dt, c.world)
        if self.overlay is not None:
            return
        if c.mode == "defeat" and not c.busy:
            self.scene, self.sel = "defeat", 0
            return
        if c.mode == "victory":
            self._record_completion()
            self.scene, self.sel = "victory", 0
            return
        if c.busy:
            c.update(0.0, Command())          # runs queued calls only; world stays frozen
            self.accum = 0.0
            return
        if self.hitstop > 0:
            self.hitstop = max(0.0, self.hitstop - dt)
            return
        self.accum += dt
        while self.accum >= C.SIM_DT:
            self.accum -= C.SIM_DT
            cmd = self.human_command()
            self.pending = dict(attack=False, q=False, e=False, rock=False, dash=False,
                                guard_tap=False)
            c.update(C.SIM_DT, cmd)
            evs = c.frame_events
            self.renderer.feed(evs)
            if self.settings.get("hitstop", True):
                stop = 0.0
                for ev in evs:
                    if ev.kind == "hit" and ev.get("kind") == "weapon":
                        stop = max(stop, HITSTOP["heavy_hit" if ev["damage"] >= 20 else "hit"])
                    elif ev.kind in HITSTOP:
                        stop = max(stop, HITSTOP[ev.kind])
                if stop > 0:
                    self.hitstop = min(0.1, max(self.hitstop, stop))
                    break
            if c.busy or c.mode != "explore" and c.mode != "encounter":
                self.accum = 0.0
                self.clear_input()
                break

    def _record_completion(self) -> None:
        s = self.camp.state
        rec = {"route": s.route, "god": s.final_god, "seed": s.seed}
        comps = self.settings.setdefault("completions", [])
        if rec not in comps:
            comps.append(rec)
            game.write_settings(self.settings)

    # ------------------------------------------------------------ drawing
    def draw(self) -> None:
        pg = self.pg
        self.screen = pg.display.get_surface()
        self.ui.begin(self.screen, self.mouse)
        self.screen.fill(C.BG)
        self.disp.shake = (0.0, 0.0)
        if self.scene in ("play", "defeat", "victory") and self.camp is not None:
            self.draw_play()
        if self.scene not in ("play", "training"):
            getattr(self, f"draw_{self.scene}")()

    def draw_play(self) -> None:
        pg = self.pg
        c = self.camp
        m = c.map
        mw, mh = m["size"]
        p = c.player
        cx = min(max(0.0, p.x - C.LOGICAL_W / 2), max(0, mw - C.LOGICAL_W))
        cy = min(max(0.0, p.y - C.LOGICAL_H / 2 - 10), max(0, mh - C.LOGICAL_H))
        cx, cy = int(cx), int(cy)
        self.cam = (cx, cy)
        sx, sy = self.renderer.shake_offset(c.world) if self.overlay is None else (0, 0)
        if self.world_surf is None or self.world_surf.get_size() != (mw, mh):
            self.world_surf = pg.Surface((mw, mh))
        self.renderer.draw_campaign(self.world_surf, c, self.cam)
        if self.renderer.debug:
            self.renderer.draw_debug_world(self.world_surf, c)
        view = self.world_surf.subsurface(pg.Rect(cx, cy, min(C.LOGICAL_W, mw),
                                                  min(C.LOGICAL_H, mh)))
        d = self.disp
        w, h = int(view.get_width() * d.scale), int(view.get_height() * d.scale)
        img = pg.transform.scale(view, (max(1, w), max(1, h)))
        self.screen.blit(img, (int(d.ox + sx * d.scale), int(d.oy + sy * d.scale)))
        d.shake = (sx - cx, sy - cy)
        self.renderer.draw_labels(self.ui, d, c.world)
        self.draw_world_labels()
        # Keep the CAMERA in the shared transform between frames. Commands are
        # built in update_play(), which runs before draw(), so the next frame's
        # mouse -> world conversion uses whatever is left here. Zeroing it made
        # the campaign aim as though the camera sat at the map origin, so aim
        # drifted by the entire camera offset as soon as the map scrolled.
        # Screen shake is dropped; only the camera belongs in the lasting value.
        d.shake = (-float(cx), -float(cy))
        self.draw_hud()
        if self.overlay == "pause":
            self.draw_pause()
        elif self.overlay in ("menu", "inventory"):
            self.draw_menu()
        elif c.busy:
            self.draw_script()

    def draw_world_labels(self) -> None:
        c, d, ui = self.camp, self.disp, self.ui
        m = c.map
        for hut in m.get("huts", []):
            x, y = d.world_to_screen(hut["position"][0], hut["position"][1] + 12)
            ui.text_at(hut["title"], x, y, 5, C.GOLD)
        ex, ey = m["exit"]
        if m.get("kind") != "divine":
            x, y = d.world_to_screen(ex, ey + 20)
            ui.text_at(T("objective.exit") if m.get("kind") != "hub" else T("objective.trial"),
                       x, y, 5, C.GOLD)
        if c.state.floor < 0:
            ax, ay = content.campaign()["hub"]["archivist"]
            x, y = d.world_to_screen(ax, ay + 14)
            ui.text_at("The Archivist", x, y, 5, C.TEXT)
        if m.get("kind") == "divine":
            from .campaign import WARDEN_POS
            x, y = d.world_to_screen(WARDEN_POS[0], WARDEN_POS[1] + 14)
            ui.text_at("The Warden", x, y, 5, C.TEXT)

    # ---- HUD
    def draw_hud(self) -> None:
        ui, c = self.ui, self.camp
        s, p = c.state, c.player
        ui.rect(0, 0, C.LOGICAL_W, 30, C.WALL_DARK, alpha=225)
        ui.bar(6, 4, 120, 6, p.hp / p.max_hp, C.HP_COL)
        if c.regen > 0:
            # Show the healing still owed as a paler segment ahead of real HP,
            # so the player can see what a hit is about to cost them.
            x0 = 6 + 120 * min(1.0, p.hp / p.max_hp)
            x1 = 6 + 120 * min(1.0, (p.hp + c.regen) / p.max_hp)
            if x1 > x0:
                ui.rect(x0, 4, x1 - x0, 6, (60, 132, 86), alpha=205)
        ui.text(f"{T('hud.hp')} {p.hp:.0f}/{p.max_hp:.0f}", 130, 3, 5.5)
        if c.regen > 0:
            ui.text(f"+{c.regen:.0f}", 164, 3.5, 5, (122, 216, 152))
        if getattr(p, "ward", 0) > 0:
            ui.text(T("hud.ward", seconds=f"{p.ward:.1f}"), 176, 3, 5.5, (180, 230, 255))
        lo = p.loadout
        if lo.can_guard:
            frac = p.guard_meter / C.GUARD_MAX
            ui.bar(6, 13, 60, 4, frac, C.ROCK_COL)
            ui.text(T("hud.rock", name=PT.short_name(lo.rock_id)), 70, 11.5, 5, C.ROCK_COL)
        else:
            cd = p.spell_cd[2] if len(p.spell_cd) > 2 else 0
            ui.text(T("hud.rock", name=PT.short_name(lo.rock_id))
                    + (f" {cd:.1f}s" if cd > 0 else f" {T('hud.ready')}"),
                    6, 11.5, 5, C.ROCK_COL if cd <= 0 else C.TEXT_DIM)
        x = 6
        for i, key in enumerate(("Q", "E")):
            sp = lo.spells[i]
            cd = p.spell_cd[i]
            ui.rect(x, 20, 70, 8, (34, 40, 54) if cd <= 0 else (24, 26, 34), radius=1)
            ui.text(T("hud.spell", key=key, name=PT.short_name(sp.key))
                    + (f" {cd:.1f}s" if cd > 0 else ""), x + 2, 20.3, 4.8,
                    C.PAPER_COL if cd <= 0 else C.TEXT_DIM)
            x += 73
        ui.text(T("hud.dash_ready") if p.dash_cd <= 0 else
                T("hud.dash_cooldown", seconds=f"{p.dash_cd:.1f}"), x + 2, 20.3, 4.8,
                C.SCISSORS_COL if p.dash_cd <= 0 else C.TEXT_DIM)
        ui.text(PT.short_name(lo.weapon_id), 150, 11.5, 5, C.SCISSORS_COL)
        ui.text(self.covenant_hud(), 634, 3, 5.5, C.GOLD, align="right")
        ui.text(f"{T('hud.gold')} {s.gold}", 634, 11.5, 5.5, C.GOLD, align="right")
        ui.text(f"{c.map['name']}  -  {self.objective()}", 634, 20.3, 4.8, C.TEXT_DIM,
                align="right")
        r = c.world.rival
        if c.is_group:
            self.draw_group_hud()                     # PKG-002: count + one bar per foe
        elif r is not None:
            ui.panel(170, 33, 300, 18, accent=C.HOSTILE)
            title = PT.phase_title(c.enemy_id, c.world.director.title) \
                if c.world.director and c.world.director.phase >= 1 else \
                (c.world.director.title if c.world.director else "")
            ui.text(r.name + (f" — {title}" if title else ""), 320, 34, 5.5, C.HOSTILE,
                    align="center")
            ui.bar(176, 43, 288, 4, r.hp / r.max_hp, C.HP_COL)
        # bottom hint / toasts / tutorial
        tgt = c.nearby()
        hint = ""
        if tgt and tgt[0] == "hut":
            hint = T("objective.service", name=tgt[1]["title"])
        elif tgt:
            hint = T("objective.talk", name=f"the {tgt[1].title()}")
        if hint and not c.busy and self.overlay is None:
            ui.panel(220, 330, 200, 14, accent=C.GOLD)
            ui.text(hint, 320, 337, 6, C.GOLD, align="center", valign="middle")
        for i, (txt, left) in enumerate(c.toasts[-3:]):
            # Larger, gold, and on a plate: at 6.5 in plain text these were lost
            # against the tiled floor. The plate fades out with the toast.
            y = 56 + i * 16
            w = max(90.0, ui.width(txt, 9) + 22)
            fade = max(0.0, min(1.0, left / 0.6))
            ui.rect(320 - w / 2, y, w, 15, (10, 12, 18), alpha=int(170 * fade), radius=3)
            ui.rect(320 - w / 2, y, w, 15, C.GOLD, alpha=int(90 * fade), border=1, radius=3)
            ui.text(txt, 320, y + 7.5, 9, C.GOLD, align="center", valign="middle")
        step = c.tutorial_step
        if step is not None and not c.busy:
            n = len(content.story()["tutorial"]["steps"])
            ui.panel(120, 290, 400, 36, accent=C.GOLD)
            ui.text(f"Lantern Lessons {c.tutorial + 1}/{n} — {step['speaker']}", 128, 293, 5.5,
                    C.GOLD)
            ui.para(step["text"], 128, 301, 384, 5, C.TEXT)
            ack = step["id"] in ("interact", "finish")
            ui.text((T("dialogue.tutorial_continue") + "   " if ack else "")
                    + T("dialogue.tutorial_end"), 512, 293,
                    4.8, C.TEXT_DIM, align="right")

    def draw_group_hud(self) -> None:
        """PKG-002 group indicator: remaining/total and a small HP bar per live foe
        (elites in gold, listed first). Boss encounters keep the single boss bar."""
        ui, c = self.ui, self.camp
        en = sorted(c.world.enemies, key=lambda f: (not getattr(f, "elite", False), f.fid))
        ui.panel(170, 33, 300, 20, accent=C.HOSTILE)
        waiting = len(c.pending)
        ui.text(T("objective.remaining", remaining=c.enemies_remaining, total=c.group_total)
                + ("  " + T("objective.pending", pending=waiting) if waiting else ""),
                320, 34, 5.5, C.HOSTILE,
                align="center")
        n = max(1, len(en))
        bw = min(70.0, 288.0 / n - 3)
        x = 320 - (bw + 3) * n / 2
        for f in en:
            col = C.GOLD if getattr(f, "elite", False) else C.HP_COL
            ui.bar(x, 44, bw, 4, f.hp / f.max_hp, col)
            x += bw + 3

    def objective(self) -> str:
        c = self.camp
        m = c.map
        if c.mode == "encounter":
            if c.is_group or c.world.rival is None:
                return T("objective.group", remaining=c.enemies_remaining, total=c.group_total)
            return T("objective.boss", name=c.world.rival.name)
        if m.get("kind") == "hub":
            return T("objective.hub")
        missing = [e for e in m.get("encounters", []) if e.get("required")
                   and e["id"] not in c.state.cleared]
        if missing:
            return T("objective.required", name=PT.encounter_name(missing[0]))
        return T("objective.exit_open")

    def covenant_hud(self) -> str:
        """Covenant line of the HUD: short route name, rank and its resource."""
        c = self.camp
        s, p = c.state, c.player
        cov = PT.data()["covenants"][s.route]
        if s.route == "unblessed":
            return cov["hud"]                          # no ranks on this path
        name = content.story()["routes"][s.route]["name"].split(" ")[0]
        if s.route == "veyra":
            from .world import MAX_ANCHORS
            cap = 1 if s.rank == 0 else MAX_ANCHORS
            res = cov["hud"].format(count=len(c.world.anchors), capacity=cap)
        else:
            flag = p.resolve if s.route == "kharos" else p.flow
            res = cov["hud_locked"] if s.rank == 0 else \
                cov["hud_ready"] if flag else cov["hud_empty"]
        return f"{name} · {T('hud.rank', rank=s.rank)} · {res}"

    # ---- overlays
    def draw_script(self) -> None:
        ui, c = self.ui, self.camp
        entry = c.script[0]
        if entry[0] == "say":
            idx = min(self.dlg_idx, len(entry[1]) - 1)
            speaker, text = entry[1][idx]
            self._dlg_begin((id(entry), idx))
            shown = self._dlg_shown(text)
            ui.dim(90)
            ui.panel(30, 246, 580, 100, accent=C.GOLD)
            if speaker:
                ui.text(speaker, 42, 252, 8, C.GOLD)
            ui.para(text[:shown], 42, 266 if speaker else 256, 556, 7.5, C.TEXT)
            hint = T("dialogue.next") if shown >= len(text) else T("dialogue.reveal")
            ui.text(f"{idx + 1}/{len(entry[1])}   {hint}   {T('dialogue.skip')}",
                    598, 336, 5, C.TEXT_DIM, align="right")
        elif entry[0] == "choice":
            opts = entry[2]
            ui.dim(140)
            h = 40 + 22 * len(opts)
            ui.panel(170, 170 - h / 2, 300, h, accent=C.GOLD)
            ui.text(entry[1], 320, 178 - h / 2, 7.5, C.GOLD, align="center")
            for i, (label, _) in enumerate(opts):
                ui.button(190, 200 - h / 2 + i * 22, 260, 18, label, action=i, size=6.5,
                          selected=i == self.sel)

    def draw_pause(self) -> None:
        ui = self.ui
        ui.dim(150)
        items = self.pause_items()
        ui.panel(200, 70, 240, 60 + 22 * len(items), accent=C.GOLD)
        ui.text("PAUSED", 320, 78, 12, C.GOLD, align="center")
        for i, it in enumerate(items):
            ui.button(230, 100 + i * 22, 180, 18, it, action=i, size=7, selected=i == self.sel)
        if self.camp.mode == "encounter":
            ui.para(T("pause.combat_warning"), 210, 104 + 22 * len(items), 220, 5.5,
                    C.HOSTILE)
        else:
            ui.para("Progress is saved automatically at safe points.", 210,
                    104 + 22 * len(items), 220, 5.5)

    def draw_menu(self) -> None:
        """Fade and lift the whole overlay in as one piece when it opens."""
        t = 1.0 if self._instant else min(1.0, self._menu_t / MENU_IN_S)
        if t >= 1.0:
            self._draw_menu_body()
            return
        ease = 1.0 - (1.0 - t) ** 3                 # ease out
        pg = self.pg
        layer = pg.Surface(self.screen.get_size(), pg.SRCALPHA)
        prev = self.ui.s
        self.ui.s = layer
        self._draw_menu_body()
        self.ui.s = prev
        layer.set_alpha(int(255 * ease))
        self.screen.blit(layer, (0, int((1.0 - ease) * MENU_RISE * self.disp.scale)))

    def _draw_menu_body(self) -> None:
        pg = self.pg
        ui, m = self.ui, self.menu
        hut = m["hut"]
        if hut is not None:
            sw, sh = self.screen.get_size()
            img = self.assets.image(hut.get("art", ""), (sw, sh))
            if img is not None:
                self.screen.blit(img, (0, 0))
            else:
                self.screen.fill((30, 26, 34))
            ui.dim(150)
            title = hut["title"]
            sub = PT.data()["services"].get(hut.get("type", ""), hut.get("intro", ""))
        else:
            ui.dim(200)
            title = T("pause.inventory")
            sub = T("inventory.safe" if self.camp.mode == "explore" else "inventory.combat")
        s = self.camp.state
        ui.text(title, 320, 12, 12, C.GOLD, align="center")
        ui.para(sub, 40, 30, 560, 6, C.TEXT)
        ui.text(f"Gold {s.gold}    HP {self.camp.player.hp:.0f}/{s.max_hp:.0f}", 600, 12, 6,
                C.GOLD, align="right")
        entries = self.menu_entries()
        m["sel"] = min(m["sel"], max(0, len(entries) - 1))
        ui.panel(20, 50, 300, 280, accent=C.WALL_TOP)
        top = max(0, m["sel"] - 11)
        for i, e in enumerate(entries[top:top + 13]):
            idx = top + i
            row_y = 56 + i * 21
            ui.button(26, row_y, 288, 18, "", action=("entry", idx), selected=idx == m["sel"])
            # Every row keeps the same small square free on the left so the
            # labels line up whether or not the item has a picture yet.
            picture = item_icons.icon(e.get("icon", ""))
            if picture is not None:
                ui.sprite(picture, 31, row_y + 3, 12)
            ui.text(e["label"], 47, row_y + 4, 6, C.TEXT)
            ui.text(e["right"], 308, row_y + 4, 6, C.GOLD, align="right")
        ui.panel(330, 50, 290, 280, accent=C.WALL_TOP)
        if entries:
            e = entries[m["sel"]]
            ui.text(e["label"], 340, 56, 7.5, C.GOLD)
            yy = ui.para(e["detail"], 340, 72, 270, 6, C.TEXT)
            if e.get("stats"):
                yy = ui.para(e["stats"], 340, yy + 3, 270, 6, C.GOLD)
            for line in e.get("extra", ()):
                yy = ui.para(line, 340, yy + 3, 270, 5.5, C.TEXT_DIM)
            for j, (label, _, conf) in enumerate(e["actions"]):
                ui.button(340 + j * 92, 280, 86, 18, label, action=("action", j), size=6.5,
                          selected=j == m["act"])
        eq = s.equipped
        ui.text(f"Equipped: {gear.item_name(eq['weapon'])} | {gear.item_name(eq['rock'])} | "
                f"Q {gear.SPELLS[eq['q']].name} | E {gear.SPELLS[eq['e']].name}",
                320, 334, 5.5, C.TEXT_DIM, align="center")
        ui.button(560, 300, 54, 16, T("inventory.back"), action="close", size=5.5)
        if m["msg"]:
            # Wrapped and kept left of the Back button at x=560; a long line
            # centred on 475 used to run straight underneath it.
            ui.para(m["msg"], 340, 302, 208, 5.5, C.TEXT)
        if m["confirm"]:
            ui.dim(120)
            ui.panel(170, 140, 300, 70, accent=C.GOLD)
            ui.para(m["confirm"][0], 182, 150, 276, 7, C.TEXT)
            ui.button(200, 184, 100, 18, T("confirm.yes"), action="confirm_yes", size=6)
            ui.button(340, 184, 100, 18, T("confirm.no"), action="confirm_no", size=6)

    def _draw_selector(self, x: float, y0: float, w: float, h: float, step: float) -> None:
        """Accent bar that slides to the selected row, drawn behind the buttons."""
        y = y0 + self._sel_f * step
        self.ui.rect(x - 4, y - 2, w + 8, h + 4, C.GOLD, alpha=34, radius=3)
        self.ui.rect(x - 4, y - 2, 2.5, h + 4, C.GOLD, alpha=170, radius=1)

    # ---- scenes
    def draw_home(self) -> None:
        ui = self.ui
        from .equipment import Discipline
        ui.text("CROWN OF THE THREE HANDS", 320, 40, 20, C.GOLD, align="center")
        for i, d in enumerate((Discipline.DEFENSE, Discipline.MAGIC, Discipline.WEAPON)):
            ui.glyph(d, 260 + i * 60, 90, 10)
        self._draw_selector(240, 120, 160, 20, 24)
        for i, it in enumerate(HOME_ITEMS):
            enabled = it != "Continue" or self.continue_ok or self.save_status == "corrupt"
            label = T("home." + HOME_LABEL_KEYS[it])
            if it == "Continue" and self.save_status == "corrupt":
                label = T("home.corrupt_button")
            ui.button(240, 120 + i * 24, 160, 20, label, action=i, size=7.5, enabled=enabled,
                      selected=i == self.sel)
        msg = self.message or (T("home.corrupt_explanation")
                               if self.save_status == "corrupt" else "")
        if msg:
            ui.para(msg, 120, 272, 400, 5.5, C.HOSTILE)
        comps = self.settings.get("completions", [])
        if comps:
            ui.text(T("home.completions", count=len(comps)), 320, 300, 6, C.GOLD,
                    align="center")

    def draw_confirm_new(self) -> None:
        ui = self.ui
        ui.panel(170, 120, 300, 100, accent=C.HOSTILE)
        ui.para(T("home.new_warning"), 186, 132, 268, 7, C.TEXT)
        ui.button(190, 180, 120, 20, T("home.confirm_new"), action=0, selected=self.sel == 0)
        ui.button(330, 180, 120, 20, T("home.cancel"), action=1, selected=self.sel == 1)

    def draw_covenant(self) -> None:
        ui = self.ui
        routes = content.story()["routes"]
        ui.text("Choose your covenant (permanent for this run)", 320, 16, 10, C.GOLD,
                align="center")
        from .equipment import Discipline
        route_glyph = {"kharos": Discipline.DEFENSE, "veyra": Discipline.MAGIC,
                       "syth": Discipline.WEAPON}      # unblessed: no discipline -> ring
        for i, r in enumerate(ROUTE_ORDER):
            x = 14 + i * 156
            sel = i == self.sel
            ui.button(x, 40, 148, 250, "", action=i, selected=sel)
            ui.glyph(route_glyph.get(r), x + 74, 62, 9)
            ui.text(routes[r]["name"], x + 74, 80, 6.5, C.GOLD if sel else C.TEXT,
                    align="center")
            for ln, yy, size, col in self.covenant_card(r, x):
                ui.text(ln, x + 6, yy, size, col, shadow=False)
        ui.para(T("shared_covenant_footer"), 30, 298, 580, 6, C.TEXT_DIM)
        ui.text("Left/Right select   Enter confirm   Esc back", 320, 340, 5.5, C.TEXT_DIM,
                align="center")

    def covenant_card(self, route: str, x: float = 0.0):
        """Lines of one covenant card: [(text, y, size, colour)]: tagline, card text,
        the rank-zero and detail lines, then the patron's choose line, all inside the
        148x250 card."""
        ui = self.ui
        cov = PT.data()["covenants"][route]
        rows, y = [], 94.0
        for text, size, col, gap in ((cov["tagline"], 6, C.GOLD, 4),
                                     (cov["card"], 5.5, C.TEXT, 4),
                                     (cov["locked"], 5, C.TEXT, 3),
                                     (cov["detail"], 5, C.TEXT, 5),
                                     (content.story()["routes"][route]["choose"], 5, C.TEXT_DIM, 0)):
            for ln in ui.wrap(text, 136, size):
                rows.append((ln, y, size, col))
                y += size * 1.25
            y += gap
        return rows

    def draw_settings(self) -> None:
        ui = self.ui
        ui.dim(200)
        ui.text(T("settings.title").upper(), 320, 60, 12, C.GOLD, align="center")
        rows = self.setting_rows()
        self._draw_selector(220, 100, 200, 20, 24)
        for i, (label, key, kind) in enumerate(rows):
            y = 100 + i * 24
            if kind == "slider":
                level = int(self.settings.get(key, music.DEFAULT_VOLUME))
                ui.button(220, y, 200, 20, "", action=i, selected=i == self.sel)
                ui.text(label, 228, y + 7, 6, C.TEXT, valign="middle")
                ui.bar(316, y + 7, 70, 6, level / 100, C.GOLD)
                ui.text(f"{level}%", 412, y + 7, 6, C.GOLD, align="right", valign="middle")
            else:
                ui.button(220, y, 200, 20,
                          f"{label}: {'On' if self.settings.get(key) else 'Off'}",
                          action=i, selected=i == self.sel)
        ui.button(220, 100 + len(rows) * 24, 200, 20, T("settings.back"), action=len(rows),
                  selected=self.sel == len(rows))
        y = 100 + (len(rows) + 1) * 24 + 14
        note = T("settings.detail") + " Use Left and Right to set the volume."
        if self.sel < len(rows) and rows[self.sel][1] == "hitstop":
            note += " " + T("settings.hitstop_detail")
        for ln in ui.wrap(note, 300, 5.5):
            ui.text(ln, 320, y, 5.5, C.TEXT_DIM, align="center", shadow=False)
            y += 8
        y += 10
        ui.text(T("settings.save_location"), 320, y, 5.5, C.TEXT_DIM, align="center",
                shadow=False)
        y += 9
        for ln in ui.wrap(str(game.save_path()), 460, 4.5):
            ui.text(ln, 320, y, 4.5, C.TEXT_DIM, align="center", shadow=False)
            y += 7

    def credits_layout(self):
        """Where each line of the credits goes: [(text, x, y, size, colour, align)].

        The notes are wrapped to the screen width, and their text shrinks a
        step at a time until everything ends above the "back" hint.
        """
        ui = self.ui
        rows, y = [], 26
        for i, ln in enumerate(content.story()["credits"]):
            if i == 0:
                rows.append((ln, 320, y, 8, C.GOLD, "center"))
                y += 16
            else:
                rows.append((ln, 320, y, 6, C.TEXT, "center"))
                y += 11
        top = y + 6
        for size in (6, 5.5, 5, 4.5, 4):
            notes, y = [], top
            for para in CREDITS_NOTES:
                for ln in ui.wrap(para, 520, size):
                    notes.append((ln, 60, y, size, C.TEXT_DIM, "left"))
                    y += size * 1.25
                y += 4
            if y - 4 <= CREDITS_BOTTOM:
                break
        return rows + notes

    def draw_credits(self) -> None:
        ui = self.ui
        for ln, x, y, size, col, align in self.credits_layout():
            ui.text(ln, x, y, size, col, align=align, shadow=align == "center")
        ui.text("[Esc / Enter / Click] back", 320, 340, 5.5, C.TEXT_DIM, align="center")

    def draw_defeat(self) -> None:
        ui = self.ui
        if self.camp is not None and self.camp.busy:
            self.draw_script()
            return
        ui.dim(170)
        ui.panel(180, 110, 280, 130, accent=C.HOSTILE)
        ui.text(T("defeat.title"), 320, 120, 14, C.HOSTILE, align="center")
        ui.para(T("defeat.body"), 196, 142, 248, 6, C.TEXT)
        ui.button(220, 180, 200, 20, T("defeat.retry"), action=0, selected=self.sel == 0)
        ui.button(220, 206, 200, 20, T("defeat.return"), action=1, selected=self.sel == 1)

    def draw_victory(self) -> None:
        ui = self.ui
        s = self.camp.state if self.camp else None
        ui.dim(190)
        ui.panel(150, 80, 340, 190, accent=C.GOLD)
        ui.text(T("victory.title"), 320, 92, 14, C.GOLD, align="center")
        if s:
            img = self.assets.image("props/crown", (48, 48))
            if img is not None:
                x, y = self.disp.ui(296, 116)
                big = self.pg.transform.scale(img, (int(48 * self.disp.scale / 1),) * 2) \
                    if self.disp.scale >= 1 else img
                self.screen.blit(big, (x, y))
            ui.text(content.story()["routes"][s.route]["name"], 320, 170, 7, C.TEXT,
                    align="center")
            ui.text(T("victory.god", god=content.enemy(s.final_god)["name"], gold=s.gold), 320,
                    184, 6, C.TEXT_DIM, align="center")
        ui.button(220, 210, 200, 20, T("victory.credits"), action=0, selected=self.sel == 0)
        ui.button(220, 236, 200, 20, T("victory.return"), action=1, selected=self.sel == 1)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m prototype_v3",
                                 description="Crown of the Three Hands")
    ap.add_argument("--arena", action="store_true", help="open the V3.1 combat lab directly")
    ap.add_argument("--autoplay", action="store_true", help="combat lab: spectate AI vs AI")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--headless", action="store_true", help="SDL dummy video driver")
    ap.add_argument("--frames", type=int, default=None, help="quit after N frames")
    ap.add_argument("--weapon", default="swift")
    ap.add_argument("--rival-weapon", default="heavy")
    ap.add_argument("--personality", default=None)
    ap.add_argument("--no-pillars", action="store_true")
    args = ap.parse_args(argv)
    if args.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    try:
        if args.arena or args.autoplay:
            from .app import App
            app = App(seed=args.seed or 0, autoplay=args.autoplay, weapon=args.weapon,
                      rival_weapon=args.rival_weapon, personality=args.personality,
                      pillars=not args.no_pillars)
        else:
            app = CampaignApp(seed=args.seed)
    except ImportError:
        print("pygame is not installed: python -m pip install -r prototype_v3/requirements.txt")
        return 1
    app.loop(max_frames=args.frames)
    return 0
