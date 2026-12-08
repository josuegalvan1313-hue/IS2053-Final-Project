"""Pygame application for the Prototype 0.3 combat laboratory.

Scenes: setup (loadout / mode / rival personality), play (with pause), result.
The human (fighter 0) and every AI produce `sim.Command`s that go through the
SAME `Arena.step`; this module only maps devices to commands and draws.

Input-consumption design (short / long frames):
  * Edge presses (LMB attack, Q/E spells, Space dash) are collected from
    pygame events into `self.pending`. They are copied into the Command of the
    FIRST fixed simulation step that runs afterwards, then cleared. If a frame
    is shorter than SIM_DT and no step runs, the press waits for the next frame
    (never lost); because it is cleared after one step it is never repeated
    on later steps or frames.
  * Held inputs (movement keys, RMB / Shift guard) are tracked from KEYDOWN /
    KEYUP and MOUSEBUTTONDOWN / UP events and read every step. They are cleared
    on focus loss so nothing sticks.
"""
from __future__ import annotations

import argparse
import math
import os

from . import config as C
from .equipment import (ARCANE_BOLT, KITE_SHIELD, RUNE_GLYPH, WEAPONS, Discipline, Loadout)
from .sim import Arena, Command

# --- round-start countdown -------------------------------------------------
COUNT_N = 3           # counts before the duel begins
COUNT_S = 0.6         # seconds per count
GO_S = 0.35           # "GO!" flash after the last count

WEAPON_KEYS = ("swift", "heavy")
MODES = ("Player vs Rival", "Spectate: Rival vs Rival")
PAUSE_ITEMS = ("Resume", "Restart round", "Back to setup", "Screen shake", "Hit-stop", "Quit")
# Display labels (PKG-004 copy) for PAUSE_ITEMS; the identities above pick the action.
PAUSE_LABEL_KEYS = ("resume", "restart", "setup", "shake", "hitstop", "exit")


def TT(key: str, **kw) -> str:
    """Training copy (content/player_text.json, section "training")."""
    from .player_text import t
    return t("training." + key, **kw)


def TT_hud(key: str) -> str:
    from .player_text import t
    return t("hud." + key)


def weapon_label(w) -> str:
    """Display-only alias (Wayfarer's Sword / Granite Hammer); Weapon.name and
    WEAPON_BY_NAME, which the AI uses, are unchanged."""
    from .player_text import data
    return data()["training"]["display_aliases"].get(w.key, w.name)
# V0.3.1 presentation hit-stop: a short, bounded pause of WALL-CLOCK stepping after impacts.
# The fixed-step simulation sequence is unchanged (determinism kept) and pending input
# edges stay pending until a step consumes them.
HITSTOP = {"hit": 0.035, "heavy_hit": 0.06, "parry": 0.07, "guard_break": 0.08, "ko": 0.10}
HITSTOP_MAX = 0.10
MOVE_KEYS = None   # filled lazily with pygame key constants


class App:
    def __init__(self, seed: int = 0, autoplay: bool = False, weapon: str = "swift",
                 rival_weapon: str = "heavy", personality: str | None = None,
                 pillars: bool = True):
        import pygame
        self.pg = pygame
        pygame.display.init()
        pygame.font.init()
        dummy = os.environ.get("SDL_VIDEODRIVER") == "dummy"
        flags = 0 if dummy else pygame.RESIZABLE
        self.screen = pygame.display.set_mode((C.WINDOW_W, C.WINDOW_H), flags)
        pygame.display.set_caption(f"Crown of the Three Hands — Combat Lab {C.VERSION}")
        from .render import WorldRenderer
        from .rival import PERSONALITIES
        from .ui import UI, Display
        self.disp = Display(*self.screen.get_size())
        self.ui = UI(self.screen, self.disp)
        self.world_surf = pygame.Surface((C.LOGICAL_W, C.LOGICAL_H))
        self.renderer = WorldRenderer(seed)
        self.personalities = list(PERSONALITIES)
        self.clock = pygame.time.Clock()
        self.seed = seed
        self.weapon_idx = WEAPON_KEYS.index(weapon) if weapon in WEAPON_KEYS else 0
        self.rival_weapon_idx = WEAPON_KEYS.index(rival_weapon) if rival_weapon in WEAPON_KEYS else 1
        self.personality_idx = (self.personalities.index(personality)
                                if personality in self.personalities else 0)
        self.mode = 1 if autoplay else 0
        self.pillars = pillars
        self.setup_row = 0
        self.scene = "setup"
        self._count = None     # [step, counts_left, go_left] while counting in
        self._instant = os.environ.get("SDL_VIDEODRIVER") == "dummy"
        self.arena: Arena | None = None
        self.controllers: dict = {}
        self.paused = False
        self.pause_idx = 0
        self.slowmo = False
        self.accum = 0.0
        self.running = True
        self.result_delay = 0.0
        self.mouse = (0, 0)
        self.hitstop_enabled = True
        self.hitstop = 0.0
        self.keys_down: set = set()
        self.guard_mouse = False
        self.pending = dict(attack=False, spell=[False, False], dash=False, guard_tap=False)
        self.steps_run = 0
        if autoplay:
            self.start_round()

    # ------------------------------------------------------------ setup
    @property
    def spectating(self) -> bool:
        return self.mode == 1

    def loadouts(self) -> tuple[Loadout, Loadout]:
        return (Loadout.of(WEAPON_KEYS[self.weapon_idx]),
                Loadout.of(WEAPON_KEYS[self.rival_weapon_idx]))

    def begin_round(self) -> None:
        """Start the round, then count in over the frozen arena."""
        self.start_round()
        if not self._instant:
            self._count = [COUNT_S, COUNT_N * COUNT_S, GO_S]

    def _tick_count(self, dt: float, events) -> None:
        pg = self.pg
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.screen = pg.display.set_mode((ev.w, ev.h), pg.RESIZABLE)
                self.disp.resize(ev.w, ev.h)
        step, left, go_left = self._count
        self.draw()                      # arena is drawn; update_* is NOT called, so it is frozen
        if left > 0.0:
            left = max(0.0, left - dt)
            self._count[1] = left
            n = max(1, math.ceil(left / step))
            grow = 1.0 - (left % step) / step
            self.ui.text(str(n), 320, 150, 34 + 12 * (1.0 - grow), C.GOLD,
                         align="center", valign="middle", shadow=False)
        else:
            go_left = max(0.0, go_left - dt)
            self._count[2] = go_left
            self.ui.text(TT("countdown")[-1], 320, 150, 30, C.GOLD, align="center", valign="middle",
                         shadow=False)
            if go_left <= 0.0:
                self._count = None
                self.clear_input()
        pg.display.flip()

    def start_round(self) -> None:
        from .rival import RivalController
        pers = self.personalities[self.personality_idx]
        names = ("Rival A", "Rival B") if self.spectating else ("Player", "Rival")
        self.arena = Arena(self.loadouts(), seed=self.seed, pillars=self.pillars, names=names)
        self.controllers = {1: RivalController(1, seed=self.seed + 1, personality=pers)}
        if self.spectating:
            other = self.personalities[(self.personality_idx + 1) % len(self.personalities)] \
                if len(self.personalities) > 1 else pers
            self.controllers[0] = RivalController(0, seed=self.seed + 11, personality=other)
        self.scene = "play"
        self.rematch_reset()

    def rematch_reset(self) -> None:
        """Full reset for a rematch: new fighters, no effects, no buffers/pending input."""
        self.arena.reset()
        for c in self.controllers.values():
            c.reset()
        self.renderer.reset()
        self.clear_input()
        self.accum = 0.0
        self.hitstop = 0.0
        self.result_delay = 0.0
        self.paused = False
        self.scene = "play"

    def clear_input(self) -> None:
        self.pending = dict(attack=False, spell=[False, False], dash=False, guard_tap=False)
        self.keys_down = set()
        self.guard_mouse = False

    # ------------------------------------------------------------ input -> Command
    def _move_vec(self) -> tuple[float, float]:
        pg = self.pg
        k = self.keys_down
        mx = (pg.K_d in k or pg.K_RIGHT in k) - (pg.K_a in k or pg.K_LEFT in k)
        my = (pg.K_s in k or pg.K_DOWN in k) - (pg.K_w in k or pg.K_UP in k)
        return float(mx), float(my)

    GUARD_KEYS = ("K_LSHIFT", "K_RSHIFT", "K_k")

    @property
    def guard_key(self) -> bool:
        """Review V3-R04: derived from the set of held keys, so releasing one guard
        key while another is still held keeps guarding."""
        return any(getattr(self.pg, k) in self.keys_down for k in self.GUARD_KEYS)

    def human_command(self) -> Command:
        """Command for the next simulation step (pending edges included)."""
        p = self.pending
        return Command(move=self._move_vec(), aim=self.disp.aim_point(*self.mouse),
                       attack=p["attack"],
                       # Review V3-R03: a guard press that was released before any step
                       # ran still reaches the sim once (the sim keeps a tapped guard up
                       # for GUARD_MIN_HOLD; parry cooldown rules are unchanged).
                       guard=self.guard_mouse or self.guard_key or p["guard_tap"],
                       spell=(p["spell"][0], p["spell"][1]), dash=p["dash"])

    def step_sim(self, dt: float) -> None:
        """Advance the arena by whole fixed steps; edges are consumed by the first."""
        a = self.arena
        self.accum += dt * (0.5 if (self.slowmo and self.spectating) else 1.0)
        while self.accum >= C.SIM_DT:
            self.accum -= C.SIM_DT
            cmds = {}
            if not self.spectating:
                cmds[0] = self.human_command()
                self.pending = dict(attack=False, spell=[False, False], dash=False, guard_tap=False)
            for fid, ctrl in self.controllers.items():
                cmds[fid] = ctrl.command(a.view(fid), C.SIM_DT)
            a.step(C.SIM_DT, cmds)
            self.steps_run += 1
            evs = a.drain_events()
            self.renderer.feed(evs)
            if self.hitstop_enabled:
                stop = 0.0
                for ev in evs:
                    if ev.kind == "hit" and ev.get("kind") == "weapon":
                        stop = max(stop, HITSTOP["heavy_hit" if ev["damage"] >= 20 else "hit"])
                    elif ev.kind in HITSTOP:
                        stop = max(stop, HITSTOP[ev.kind])
                if stop > 0:
                    self.hitstop = min(HITSTOP_MAX, max(self.hitstop, stop))
                    break                         # remaining accumulated steps run after it
            if a.done:
                self.accum = 0.0
                break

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
        if self._count is not None:
            self._tick_count(dt, events)
            return
        self.mouse = pg.mouse.get_pos()
        for ev in events:
            if ev.type == pg.QUIT:
                self.running = False
                return
            if ev.type == pg.VIDEORESIZE:
                self.screen = pg.display.set_mode((ev.w, ev.h), pg.RESIZABLE)
                self.disp.resize(ev.w, ev.h)
                continue
            if ev.type in (getattr(pg, "WINDOWFOCUSLOST", -1), getattr(pg, "ACTIVEEVENT", -2)):
                if ev.type != getattr(pg, "ACTIVEEVENT", -2) or not getattr(ev, "gain", 1):
                    self.clear_input()
                continue
            if ev.type == pg.MOUSEMOTION:
                self.mouse = ev.pos
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F3:
                self.renderer.debug = not self.renderer.debug
                continue
            if ev.type == pg.KEYDOWN and ev.key == pg.K_F5:
                self.hitstop_enabled = not self.hitstop_enabled
                self.hitstop = 0.0
                continue
            getattr(self, f"event_{self.scene}")(ev)
        getattr(self, f"update_{self.scene}")(dt)
        self.draw()
        pg.display.flip()

    # ------------------------------------------------------------ setup scene
    def event_setup(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.setup_row = (self.setup_row - 1) % 6
            elif ev.key in (pg.K_DOWN, pg.K_s, pg.K_TAB):
                self.setup_row = (self.setup_row + 1) % 6
            elif ev.key in (pg.K_LEFT, pg.K_a):
                self.change_setting(self.setup_row, -1)
            elif ev.key in (pg.K_RIGHT, pg.K_d):
                self.change_setting(self.setup_row, 1)
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                if self.setup_row == 5 or ev.key != pg.K_SPACE:
                    self.begin_round()
            elif ev.key == pg.K_ESCAPE:
                self.running = False
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
            act = self.ui.click(ev.pos)
            if act is None:
                return
            if act == "start":
                self.begin_round()
            else:
                row, value = act
                self.setup_row = row
                self.set_setting(row, value)

    def change_setting(self, row: int, step: int) -> None:
        if row == 0:
            self.mode = (self.mode + step) % len(MODES)
        elif row == 1:
            self.weapon_idx = (self.weapon_idx + step) % len(WEAPON_KEYS)
        elif row == 2:
            self.rival_weapon_idx = (self.rival_weapon_idx + step) % len(WEAPON_KEYS)
        elif row == 3:
            self.personality_idx = (self.personality_idx + step) % len(self.personalities)
        elif row == 4:
            self.pillars = not self.pillars

    def set_setting(self, row: int, value: int) -> None:
        if row == 0:
            self.mode = value
        elif row == 1:
            self.weapon_idx = value
        elif row == 2:
            self.rival_weapon_idx = value
        elif row == 3:
            self.personality_idx = value
        elif row == 4:
            self.pillars = bool(value)

    def update_setup(self, dt) -> None:
        pass

    # ------------------------------------------------------------ play scene
    def event_play(self, ev) -> None:
        pg = self.pg
        if self.paused:
            self._event_pause(ev)
            return
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_ESCAPE:
                self.paused, self.pause_idx = True, 0
                self.clear_input()
                return
            self.keys_down.add(ev.key)
            if self.spectating:
                if ev.key == pg.K_TAB:
                    self.slowmo = not self.slowmo
                elif ev.key == pg.K_SPACE:
                    self.paused, self.pause_idx = True, 0
                return
            if ev.key == pg.K_q:
                self.pending["spell"][0] = True
            elif ev.key == pg.K_e:
                self.pending["spell"][1] = True
            elif ev.key == pg.K_SPACE:
                self.pending["dash"] = True
            elif ev.key == pg.K_j:
                self.pending["attack"] = True
            elif ev.key in (pg.K_LSHIFT, pg.K_RSHIFT, pg.K_k):
                self.pending["guard_tap"] = True
        elif ev.type == pg.KEYUP:
            self.keys_down.discard(ev.key)
        elif ev.type == pg.MOUSEBUTTONDOWN and not self.spectating:
            if ev.button == 1:
                self.pending["attack"] = True
            elif ev.button == 3:
                self.guard_mouse = True
                self.pending["guard_tap"] = True
        elif ev.type == pg.MOUSEBUTTONUP:
            if ev.button == 3:
                self.guard_mouse = False

    def _event_pause(self, ev) -> None:
        pg = self.pg
        choice = None
        if ev.type == pg.KEYDOWN:
            if ev.key in (pg.K_UP, pg.K_w):
                self.pause_idx = (self.pause_idx - 1) % len(PAUSE_ITEMS)
            elif ev.key in (pg.K_DOWN, pg.K_s):
                self.pause_idx = (self.pause_idx + 1) % len(PAUSE_ITEMS)
            elif ev.key == pg.K_ESCAPE or (ev.key == pg.K_SPACE and self.spectating):
                self.paused = False
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                choice = self.pause_idx
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
            act = self.ui.click(ev.pos)
            if isinstance(act, int):
                choice = act
        if choice is None:
            return
        item = PAUSE_ITEMS[choice]
        if item == "Resume":
            self.paused = False
        elif item == "Restart round":
            self.rematch_reset()
        elif item == "Back to setup":
            self.scene, self.paused, self.arena = "setup", False, None
            self.clear_input()
        elif item == "Screen shake":
            self.renderer.shake_enabled = not self.renderer.shake_enabled
        elif item == "Hit-stop":
            self.hitstop_enabled = not self.hitstop_enabled
            self.hitstop = 0.0
        else:
            self.running = False

    def update_play(self, dt) -> None:
        a = self.arena
        if self.paused:
            return
        if self.hitstop > 0:
            self.hitstop = max(0.0, self.hitstop - dt)
            self.renderer.update(dt, a)
            return
        if a.done:
            self.result_delay += dt
            self.renderer.update(dt, a)
            if self.result_delay > 1.2:
                self.scene = "result"
                self.clear_input()
            return
        self.step_sim(dt)
        self.renderer.update(dt, a)

    # ------------------------------------------------------------ result scene
    def event_result(self, ev) -> None:
        pg = self.pg
        if ev.type == pg.KEYDOWN:
            if ev.key == pg.K_r:
                self.rematch_reset()
            elif ev.key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.scene, self.arena = "setup", None
            elif ev.key == pg.K_ESCAPE:
                self.running = False
        elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
            act = self.ui.click(ev.pos)
            if act == "rematch":
                self.rematch_reset()
            elif act == "setup":
                self.scene, self.arena = "setup", None

    def update_result(self, dt) -> None:
        self.renderer.update(dt, self.arena)

    # ------------------------------------------------------------ drawing
    def draw(self) -> None:
        pg = self.pg
        self.screen = pg.display.get_surface()
        self.ui.begin(self.screen, self.mouse)
        self.screen.fill(C.BG)
        if self.scene == "setup":
            self.disp.shake = (0.0, 0.0)
            self.draw_setup()
            return
        a = self.arena
        self.disp.shake = self.renderer.shake_offset(a) if not self.paused else (0.0, 0.0)
        self.renderer.draw_world(self.world_surf, a)
        if self.renderer.debug:
            self.renderer.draw_debug(self.world_surf, a)
        self.blit_world()
        self.renderer.draw_labels(self.ui, self.disp, a)
        self.draw_hud()
        if self.paused:
            self.draw_pause()
        elif self.scene == "result":
            self.draw_result()

    def blit_world(self) -> None:
        pg = self.pg
        d = self.disp
        w, h = int(C.LOGICAL_W * d.scale), int(C.LOGICAL_H * d.scale)
        if d.scale >= 1 and float(d.scale).is_integer():
            img = pg.transform.scale(self.world_surf, (w, h))
        else:
            img = pg.transform.smoothscale(self.world_surf, (max(1, w), max(1, h)))
        sx, sy = d.world_to_screen(0, 0)
        self.screen.blit(img, (int(round(sx)), int(round(sy))))

    # ---- setup
    def draw_setup(self) -> None:
        ui = self.ui
        ui.text("CROWN OF THE THREE HANDS", 320, 8, 14, C.GOLD, align="center")
        ui.text(f"{TT('subtitle')} ({C.VERSION})", 320, 26, 8, C.TEXT_DIM, align="center")
        rows = [
            (TT("mode"), [m for m in MODES], self.mode),
            (TT("player_weapon"), [weapon_label(WEAPONS[k]) for k in WEAPON_KEYS],
             self.weapon_idx),
            (TT("rival_weapon"), [weapon_label(WEAPONS[k]) for k in WEAPON_KEYS],
             self.rival_weapon_idx),
            (TT("personality"), [p.title() for p in self.personalities], self.personality_idx),
            (TT("pillars"), ["Off", "On"], int(self.pillars)),
        ]
        y = 44
        for r, (label, options, cur) in enumerate(rows):
            sel = self.setup_row == r
            ui.text(label, 14, y + 4, 7, C.GOLD if sel else C.TEXT)
            bw = min(96, 480 / len(options) - 4)
            for i, opt in enumerate(options):
                ui.button(100 + i * (bw + 4), y, bw, 15, opt, action=(r, i), size=6.5,
                          selected=(i == cur), accent=C.GOLD if sel else C.WALL_TOP)
            y += 20
        ui.button(260, y + 2, 120, 18, TT("start"), action="start", size=8,
                  selected=self.setup_row == 5)
        # descriptions
        y += 26
        ui.panel(10, y, 300, 330 - y - 0, accent=C.SCISSORS_COL)
        pw = WEAPONS[WEAPON_KEYS[self.weapon_idx]]
        rw = WEAPONS[WEAPON_KEYS[self.rival_weapon_idx]]
        ui.glyph(Discipline.WEAPON, 20, y + 9, 4)
        ui.text("Scissors = WEAPONS", 28, y + 5, 6.5, C.SCISSORS_COL)
        yy = y + 16
        from .player_text import data as text_data
        items = text_data()["items"]
        for label, w in (("You", pw), ("Rival", rw)):
            ui.text(f"{label}: {weapon_label(w)}", 16, yy, 6.5, C.TEXT)
            yy = ui.para(items.get(w.key, {}).get("description", w.desc), 16, yy + 9, 288, 5.5)
            dmg = " / ".join(f"{s.damage:.0f}" for s in w.stages)
            timing = "  ".join(f"{s.windup:.2f}/{s.active:.2f}/{s.recovery:.2f}"
                               for s in w.stages)
            yy = ui.para(TT("damage_line", damage_list=dmg), 16, yy + 1, 288, 5, C.TEXT_DIM)
            yy = ui.para(f"{TT('timing_header')}: {timing}", 16, yy, 288, 5, C.TEXT_DIM) + 3
        pers = self.personalities[self.personality_idx]
        from .rival import PERSONALITIES
        desc = text_data()["training"]["personalities"].get(
            pers, PERSONALITIES[pers].get("desc", ""))
        ui.text(f"{TT('personality')}: {pers.title()}", 16, yy + 2, 6, C.GOLD)
        ui.para(desc, 16, yy + 11, 288, 5.5)
        ui.panel(330, y, 300, 330 - y, accent=C.PAPER_COL)
        yy = y + 5
        ui.glyph(Discipline.DEFENSE, 340, yy + 4, 4)
        ui.text(f"Rock = DEFENSE: {KITE_SHIELD.name}", 348, yy, 6.5, C.ROCK_COL)
        yy = ui.para(TT("training_shield"), 336, yy + 10, 288, 5.5) + 3
        ui.glyph(Discipline.MAGIC, 340, yy + 4, 4)
        ui.text("Paper = SPELLS", 348, yy, 6.5, C.PAPER_COL)
        from .player_text import runtime_stats
        for sp in (ARCANE_BOLT, RUNE_GLYPH):
            ui.text(f"{sp.name}  (cast {sp.windup:.2f}s)", 336, yy + 10, 6, C.TEXT)
            yy = ui.para(items[sp.key]["description"], 336, yy + 19, 288, 5.5)
            yy = ui.para(runtime_stats(sp.key), 336, yy, 288, 5, C.TEXT_DIM)
        ui.para(TT("discipline_note"), 336, yy + 3, 288, 5.5, C.TEXT_DIM)
        ui.text("Up/Down row   Left/Right change   Enter start   Esc quit   (mouse works too)",
                320, 340, 6, C.TEXT_DIM, align="center")

    # ---- HUD
    def draw_hud(self) -> None:
        ui = self.ui
        a = self.arena
        ui.rect(0, 0, C.LOGICAL_W, C.HUD_H, C.WALL_DARK, alpha=235)
        for f in a.fighters:
            self.draw_fighter_panel(f, 4 if f.fid == 0 else 324)
        # bottom hints
        if self.spectating:
            hint = TT("spectator") + (" (ON)" if self.slowmo else "")
        else:
            hint = f"{TT('controls')} · {TT('alt_keys')} · {TT('debug')}"
        ui.rect(0, C.LOGICAL_H - C.WALL, C.LOGICAL_W, C.WALL, C.WALL_DARK, alpha=235)
        ui.text(hint, 320, C.LOGICAL_H - 8, 4.5 if not self.spectating else 5.5, C.TEXT,
                align="center", valign="middle")
        ui.text(f"{a.time:5.1f}s", C.LOGICAL_W - 6, C.LOGICAL_H - 8, 5.5, C.TEXT_DIM, align="right",
                valign="middle")

    def draw_fighter_panel(self, f, x: float) -> None:
        from .render import state_badge, team_col
        ui = self.ui
        tc = team_col(f.team)
        ui.rect(x, 2, 4, 28, tc)
        ui.text(f.name, x + 8, 1.5, 6.5, tc)
        ui.text(weapon_label(f.loadout.weapon), x + 8 + ui.width(f.name, 6.5) + 6, 2.5, 5.5,
                C.SCISSORS_COL)
        label, col = state_badge(f)
        ui.text(label, x + 310, 1.5, 6.5, col, align="right")
        # HP
        ui.bar(x + 8, 11, 150, 5, f.hp / f.max_hp, C.HP_COL)
        ui.text(f"HP {f.hp:.0f}", x + 161, 10, 5.5, C.TEXT)
        # guard meter
        gfrac = f.guard_meter / C.GUARD_MAX
        gcol = C.ROCK_COL if gfrac > 0.3 else (0xFF, 0x9A, 0x3C)
        if f.stagger > 0 and f.stagger_reason == "guard broken":
            gcol = (0x9A, 0x40, 0x30)
        ui.bar(x + 190, 11, 80, 5, gfrac, gcol)
        ui.text(TT_hud("guard"), x + 273, 10, 5.5, gcol)
        # combo pips
        stages = f.loadout.weapon.stages
        cur = -1
        if f.action is not None and f.action.kind == "weapon":
            cur = f.action.stage_index
        nxt = f.combo_next if f.combo_window > 0 else -1
        for i in range(len(stages)):
            px = x + 8 + i * 7
            col = (255, 176, 96) if i == cur else C.GOLD if i == nxt else (60, 66, 82)
            ui.rect(px, 20, 5, 5, col, radius=1)
        ui.text("combo", x + 8 + len(stages) * 7 + 1, 19, 5, C.TEXT_DIM)
        # spells
        sx = x + 70
        for i, sp in enumerate(f.loadout.spells):
            cd = f.spell_cd[i]
            ready = cd <= 0
            key = "Q" if i == 0 else "E"
            ui.rect(sx, 19, 54, 9, (34, 40, 54) if ready else (24, 26, 34), radius=1)
            ui.text(f"{key} {sp.name.split()[-1]}" + ("" if ready else f" {cd:.1f}"),
                    sx + 2, 19.5, 5, C.PAPER_COL if ready else C.TEXT_DIM)
            sx += 58
        dash_ready = f.dash_cd <= 0
        ui.text("DASH" if dash_ready else f"DASH {f.dash_cd:.1f}", sx + 2, 19.5, 5,
                C.SCISSORS_COL if dash_ready else C.TEXT_DIM)
        if f.buffer is not None:
            ui.text(TT("next_input",
                       input=f.buffer[0].replace("spell0", "Q").replace("spell1", "E")),
                    x + 310, 19.5, 5, C.GOLD, align="right")

    # ---- overlays
    def draw_pause(self) -> None:
        ui = self.ui
        ui.dim(150)
        ui.panel(220, 90, 200, 150, accent=C.GOLD)
        ui.text("PAUSED", 320, 98, 12, C.GOLD, align="center")
        for i, item in enumerate(PAUSE_ITEMS):
            label = TT("pause." + PAUSE_LABEL_KEYS[i])
            if item == "Screen shake":
                label += ": " + ("On" if self.renderer.shake_enabled else "Off")
            elif item == "Hit-stop":
                label += ": " + ("On" if self.hitstop_enabled else "Off")
            ui.button(250, 120 + i * 22, 140, 18, label, action=i, size=7,
                      selected=i == self.pause_idx)

    def draw_result(self) -> None:
        from .render import team_col
        ui = self.ui
        a = self.arena
        ui.dim(170)
        ui.panel(120, 60, 400, 230, accent=C.GOLD)
        if a.winner is None or a.winner < 0:
            title, col = TT("draw"), C.TEXT
        else:
            w = a.fighters[a.winner]
            title, col = TT("winner", name=w.name.upper()), team_col(w.team)
        ui.text(title, 320, 68, 14, col, align="center")
        ui.text(TT("time", seconds=f"{a.time:.1f}"), 320, 88, 7, C.TEXT_DIM, align="center")
        keys = ("damage", "hits", "blocks", "parries", "guard_breaks", "interrupts", "dodges",
                "casts", "whiffs", "attacks", "dashes")
        y = 104
        for f in a.fighters:
            ui.text(f.name, 260 + f.fid * 120, y, 7, team_col(f.team), align="center")
        y += 12
        for k in keys:
            ui.text(k.replace("_", " "), 140, y, 6, C.TEXT_DIM)
            for f in a.fighters:
                v = f.stats.get(k, 0)
                txt = f"{v:.0f}" if isinstance(v, float) else str(v)
                ui.text(txt, 260 + f.fid * 120, y, 6, C.TEXT, align="center")
            y += 11
        ui.button(170, 262, 140, 18, TT("rematch"), action="rematch", size=7)
        ui.button(330, 262, 140, 18, TT("setup"), action="setup", size=7)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m prototype_v3",
                                 description=f"Crown of the Three Hands — Combat Lab {C.VERSION}")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--autoplay", action="store_true", help="spectate AI vs AI directly")
    ap.add_argument("--weapon", choices=WEAPON_KEYS, default="swift")
    ap.add_argument("--rival-weapon", choices=WEAPON_KEYS, default="heavy")
    ap.add_argument("--personality", default=None)
    ap.add_argument("--no-pillars", action="store_true")
    ap.add_argument("--headless", action="store_true", help="SDL dummy video driver")
    ap.add_argument("--frames", type=int, default=None, help="quit after N frames")
    args = ap.parse_args(argv)
    if args.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    try:
        app = App(seed=args.seed, autoplay=args.autoplay, weapon=args.weapon,
                  rival_weapon=args.rival_weapon, personality=args.personality,
                  pillars=not args.no_pillars)
    except ImportError:
        print("pygame is not installed: python -m pip install -r prototype/requirements.txt")
        return 1
    app.loop(max_frames=args.frames)
    return 0
