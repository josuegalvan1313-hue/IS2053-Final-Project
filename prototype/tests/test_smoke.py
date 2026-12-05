"""Headless smoke tests of the real pygame application (SDL dummy video driver)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
pygame = pytest.importorskip("pygame")

from prototype.app import App  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="", scancode=0)


def click(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button)


@pytest.fixture
def app():
    a = App(seed=5)
    yield a
    pygame.quit()


def frames(app, n, events=()):
    app.frame(1 / 60, list(events))
    for _ in range(n - 1):
        app.frame(1 / 60, [])


def test_menu_flow_pause_debug_and_quit(app):
    assert app.scene == "title"
    frames(app, 2, [key(pygame.K_RETURN)])
    assert app.scene == "pact"
    for i, k in enumerate((pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4)):
        frames(app, 1, [key(k)])
        assert app.alleg_idx == i                    # all four allegiances selectable
    frames(app, 1, [key(pygame.K_1), key(pygame.K_RETURN)])
    assert app.scene == "loadout" and len(app.loadout) == 3
    frames(app, 1, [key(pygame.K_RIGHT)])            # change slot 1 ability
    frames(app, 1, [key(pygame.K_LEFT)])
    frames(app, 1, [key(pygame.K_RETURN)])
    assert app.scene == "play" and app.run is not None
    frames(app, 60)
    frames(app, 2, [key(pygame.K_F3)])
    assert app.r.debug
    frames(app, 2, [key(pygame.K_ESCAPE)])
    assert app.paused
    t = app.run.time
    frames(app, 30)
    assert app.run.time == t                         # pause freezes the simulation
    frames(app, 1, [key(pygame.K_ESCAPE)])
    assert not app.paused
    frames(app, 1, [pygame.event.Event(pygame.QUIT)])
    assert not app.running


def test_invalid_loadout_cannot_start(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_3), key(pygame.K_RETURN)])   # Syth: no ranged
    from prototype.rules import Ability, Element, Form
    app.loadout[0] = Ability.of(Form.RANGED, Element.ROCK)
    frames(app, 1, [key(pygame.K_RETURN)])
    assert app.scene == "loadout"


def test_reward_cards_by_mouse_and_results_restart(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_RETURN)])
    run = app.run
    while run.phase == "combat":
        run.debug_clear_enemies()
        frames(app, 1)
    assert run.phase == "reward"
    rect = app._card_rects(len(run.rewards))[1]
    frames(app, 1, [click(rect.center)])
    assert run.phase in ("explore", "forbidden")
    run.hit_player(10_000, (run.build.slots[0].ability.primary,))
    frames(app, 80)
    assert app.scene == "results"
    old = app.run
    frames(app, 1, [key(pygame.K_r)])
    assert app.scene == "play" and app.run is not old
    assert app.run.room_index == 0 and app.run.player.hp == app.run.build.max_hp


def test_autoplay_reaches_results_headless():
    a = App(seed=1, autoplay=True)
    a.alleg_idx = 1
    a._choose_pact()
    a.start_run()
    for _ in range(60 * 240):
        a.frame(1 / 60, [])
        if a.scene == "results":
            break
    assert a.scene == "results" and a.run.phase == "victory"
    pygame.quit()


def test_module_entry_point_launches_and_exits():
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    proc = subprocess.run([sys.executable, "-m", "prototype", "--headless", "--frames", "30"],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
