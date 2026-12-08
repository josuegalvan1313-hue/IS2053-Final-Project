"""Headless tests of the V3 pygame app (SDL dummy video driver)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
pygame = pytest.importorskip("pygame")

from prototype_v3 import config as C  # noqa: E402
from prototype_v3.app import App  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DT = 1 / 60


def key(k, up=False):
    return pygame.event.Event(pygame.KEYUP if up else pygame.KEYDOWN, key=k, mod=0, unicode="",
                              scancode=0)


def mouse(button, up=False, pos=(0, 0)):
    return pygame.event.Event(pygame.MOUSEBUTTONUP if up else pygame.MOUSEBUTTONDOWN,
                              button=button, pos=pos)


def frames(app, n, events=(), dt=DT):
    app.frame(dt, list(events))
    for _ in range(n - 1):
        app.frame(dt, [])


def passive(app):
    """Remove the AI so tests observe only the human's own inputs."""
    app.controllers = {}


@pytest.fixture
def app():
    a = App(seed=4)
    yield a
    pygame.quit()


def test_setup_to_play_for_both_weapons(app):
    assert app.scene == "setup"
    for widx in (0, 1):
        app.scene = "setup"
        app.weapon_idx = 1 - widx
        app.setup_row = 1
        frames(app, 1, [key(pygame.K_RIGHT)])          # cycle the weapon on row 1
        assert app.weapon_idx == widx
        frames(app, 2, [key(pygame.K_RETURN)])
        assert app.scene == "play" and app.arena is not None
        assert app.arena.fighters[0].loadout.weapon.key == ("swift", "heavy")[widx]
        assert 1 in app.controllers and 0 not in app.controllers
        frames(app, 30)
        assert app.arena.time > 0


def test_setup_by_mouse_and_spectator_mode(app):
    frames(app, 1)                                     # lay out the buttons
    spect = next(r for r, act, en in app.ui.buttons if act == (0, 1))
    frames(app, 1, [mouse(1, pos=spect.center)])
    assert app.mode == 1
    start = next(r for r, act, en in app.ui.buttons if act == "start")
    frames(app, 1, [mouse(1, pos=start.center)])
    assert app.scene == "play" and app.spectating and set(app.controllers) == {0, 1}
    frames(app, 120)
    assert app.arena.time > 0


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (1000, 700)])
@pytest.mark.parametrize("shake", [(0.0, 0.0), (3.0, -2.0)])
def test_mouse_world_mapping_matches_drawing(app, size, shake):
    app.disp.resize(*size)
    app.screen = pygame.display.set_mode(size)
    app.disp.shake = shake
    surf = app.world_surf
    surf.fill((0, 0, 0))
    surf.set_at((200, 150), (255, 0, 255))
    app.screen.fill((0, 0, 0))
    app.blit_world()
    sx, sy = app.disp.world_to_screen(200.5, 150.5)
    assert app.screen.get_at((int(sx), int(sy)))[:3] == (255, 0, 255)
    wx, wy = app.disp.screen_to_world(sx, sy)
    assert abs(wx - 200.5) < 1e-6 and abs(wy - 150.5) < 1e-6
    app.mouse = (sx, sy)
    aim = app.human_command().aim
    assert abs(aim[0] - 200.5) < 1e-6 and abs(aim[1] - 150.5) < 1e-6


def test_short_frame_press_is_consumed_exactly_once(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    passive(app)
    a = app.arena
    p = a.fighters[0]
    before = p.stats["attacks"]
    steps = app.steps_run
    tiny = C.SIM_DT / 4
    app.frame(tiny, [mouse(1)])
    assert app.steps_run == steps and app.pending["attack"]      # no step yet: kept
    for _ in range(8):
        app.frame(tiny, [])
    assert app.steps_run > steps and not app.pending["attack"]   # consumed by a step
    for _ in range(120):
        app.frame(DT, [])
    assert p.stats["attacks"] - before == 1                       # not lost, not repeated


def test_long_frame_does_not_repeat_press(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    passive(app)
    p = app.arena.fighters[0]
    app.frame(C.MAX_FRAME_DT, [key(pygame.K_q)])                  # many steps in one frame
    frames(app, 60)
    assert p.stats["casts"] == 1


def test_rmb_hold_maps_to_guard_and_release_drops_it(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    passive(app)
    p = app.arena.fighters[0]
    frames(app, 5, [mouse(3)])
    assert p.guarding
    frames(app, 5, [mouse(3, up=True)])
    assert not p.guarding


def test_focus_loss_clears_held_inputs(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    passive(app)
    frames(app, 3, [mouse(3), key(pygame.K_d)])
    assert app.guard_mouse and app.keys_down
    lost = pygame.event.Event(getattr(pygame, "WINDOWFOCUSLOST", pygame.ACTIVEEVENT), gain=0,
                              state=1)
    frames(app, 3, [lost])
    assert not app.guard_mouse and not app.keys_down
    frames(app, 12)       # V0.3.1: a raised guard lasts at least GUARD_MIN_HOLD (tap support)
    assert not app.arena.fighters[0].guarding


def test_pause_freezes_simulation_and_menu_works(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 10)
    frames(app, 1, [key(pygame.K_ESCAPE)])
    assert app.paused
    t = app.arena.time
    frames(app, 30)
    assert app.arena.time == t
    frames(app, 1, [key(pygame.K_DOWN), key(pygame.K_DOWN), key(pygame.K_DOWN),
                    key(pygame.K_RETURN)])                         # Screen shake toggle
    assert not app.renderer.shake_enabled
    frames(app, 1, [key(pygame.K_ESCAPE)])
    assert not app.paused


def test_result_screen_and_rematch_fully_resets(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    a = app.arena
    p, r = a.fighters
    frames(app, 1, [key(pygame.K_e)])                              # leave a glyph pending
    for _ in range(60):
        frames(app, 1)
    a.resolve_hit(p, r, "weapon", 1000, 0, p.x, p.y)
    frames(app, 100)
    assert app.scene == "result" and a.done
    old = list(a.fighters)
    app.event_result(key(pygame.K_r))                    # state right after the rematch
    assert app.scene == "play" and not a.done
    assert a.fighters[0] is not old[0] and a.fighters[1] is not old[1]
    assert not a.swings and not a.bolts and not a.glyphs and not a.events
    assert all(f.buffer is None and f.action is None and f.hp == f.max_hp for f in a.fighters)
    assert not app.pending["attack"] and not any(app.pending["spell"]) and not app.keys_down
    assert not app.renderer.texts and not app.renderer.particles
    frames(app, 60)                                      # and it plays on normally
    assert app.scene == "play" and a.time > 0


def test_spectator_reaches_result_or_bounded_time():
    a = App(seed=7, autoplay=True)
    for _ in range(60 * 90):
        a.frame(DT, [])
        if a.scene == "result":
            break
    assert a.scene in ("result", "play")
    if a.scene == "play":
        assert a.arena.time >= 80
    frames(a, 1, [key(pygame.K_TAB)])
    pygame.quit()


def test_overlays_and_debug_draw_without_errors(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 30, [key(pygame.K_F3)])
    assert app.renderer.debug
    frames(app, 2, [key(pygame.K_ESCAPE)])
    app.draw()
    frames(app, 1, [key(pygame.K_ESCAPE)])
    app.arena.resolve_hit(app.arena.fighters[1], app.arena.fighters[0], "weapon", 1000, 0,
                          0, 0)
    frames(app, 100)
    assert app.scene == "result"
    app.draw()


@pytest.mark.parametrize("args", [["--headless", "--frames", "60"],
                                  ["--headless", "--autoplay", "--frames", "600"]])
def test_module_entry_point(args):
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    proc = subprocess.run([sys.executable, "-m", "prototype_v3", *args], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr


def test_feedback_texts_for_every_event_kind(app):
    from prototype_v3.render import WorldRenderer
    from prototype_v3.sim import Event
    frames(app, 1, [key(pygame.K_RETURN)])
    p, r = app.arena.fighters
    rend = WorldRenderer()
    evs = [Event("hit", dict(fighter=r, attacker=p, kind="weapon", damage=8, exposed=False)),
           Event("block", dict(fighter=r, attacker=p, kind="bolt", guard_damage=30, chip=5.6)),
           Event("hit", dict(fighter=r, attacker=p, kind="bolt", damage=5.6, exposed=False)),
           Event("parry", dict(fighter=r, attacker=p, kind="weapon")),
           Event("guard_break", dict(fighter=r, attacker=p)),
           Event("interrupted", dict(fighter=r, attacker=p, spell=None)),
           Event("dodge", dict(fighter=r, source=p, kind="bolt")),
           Event("exposed", dict(fighter=p, reason="parried", seconds=0.75)),
           Event("armor", dict(fighter=r, attacker=p, damage=8)),
           Event("ko", dict(fighter=r, attacker=p))]
    rend.feed(evs)
    texts = [t.text for t in rend.texts]
    # PKG-004 final labels (render.F): same events, player-facing words
    for want in ("HIT 8", "CHIP 6", "PARRY!", "GUARD BROKEN", "INTERRUPTED", "DODGED", "EXPOSED",
                 "UNINTERRUPTED", "DEFEATED"):
        assert any(t.startswith(want) for t in texts), want
    assert any(t.startswith("BLOCK -30 guard") for t in texts)
    assert sum(t.startswith("HIT") for t in texts) == 1      # chip hit not double-reported
