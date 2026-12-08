"""Headless tests of the pygame application layer (SDL dummy video/audio)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
pygame = pytest.importorskip("pygame")

from prototype import config as C  # noqa: E402
from prototype.app import App  # noqa: E402
from prototype.rules import (COVENANT_INFO, COVENANTS, Covenant, Item,  # noqa: E402
                             generate_rewards)
from prototype.world import Pickup  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DT = 1 / 60


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="", scancode=0)


def click(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button)


def frames(app, n, events=(), dt=DT):
    app.frame(dt, list(events))
    for _ in range(n - 1):
        app.frame(dt, [])


def to_play(app, cov_index=0):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_1 + cov_index), key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_RETURN)])
    assert app.scene == "play"
    return app.run


@pytest.fixture
def app():
    a = App(seed=5)
    yield a
    pygame.quit()


@pytest.mark.parametrize("idx", range(4))
def test_menu_flow_for_every_covenant(idx):
    a = App(seed=2)
    try:
        assert a.scene == "title"
        frames(a, 1, [key(pygame.K_RETURN)])
        assert a.scene == "covenant"
        frames(a, 1, [key(pygame.K_1 + idx)])
        assert a.cov_idx == idx
        frames(a, 1, [key(pygame.K_RETURN)])
        assert a.scene == "loadout"
        frames(a, 1, [key(pygame.K_RIGHT)])          # cycle within the covenant catalog
        frames(a, 1, [key(pygame.K_LEFT)])
        frames(a, 1, [key(pygame.K_RETURN)])
        assert a.scene == "play"
        assert a.run.build.covenant is COVENANTS[idx]
        frames(a, 90)
        frames(a, 2, [key(pygame.K_F3)])
        assert a.wr.debug
        frames(a, 1, [key(pygame.K_ESCAPE)])
        assert a.paused
        t = a.run.time
        frames(a, 20)
        assert a.run.time == t                       # pause freezes the simulation
        frames(a, 1, [key(pygame.K_ESCAPE)])
        assert not a.paused
    finally:
        pygame.quit()


def test_loadout_only_offers_covenant_items(app):
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_3), key(pygame.K_RETURN)])     # Syth: melee + defense
    for _ in range(12):
        frames(app, 1, [key(pygame.K_RIGHT)])
        assert all(i.form.value != "Ranged" for i in app.loadout)
    from prototype.rules import Element, Form
    app.loadout[0] = Item.base(Form.RANGED, Element.ROCK)      # forced invalid
    frames(app, 1, [key(pygame.K_RETURN)])
    assert app.scene == "loadout"                               # cannot start


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (1000, 700)])
@pytest.mark.parametrize("shake", [(0.0, 0.0), (3.0, -2.0)])
def test_mouse_to_world_matches_what_is_drawn(app, size, shake):
    run = to_play(app)
    app.set_window_size(*size)
    d = app.disp
    assert d.win_w == size[0] and d.win_h == size[1]
    if size == (1000, 700):
        assert d.scale == 1 and d.oy > 0              # letterboxed, integer scale
    else:
        assert d.scale == size[0] // 640
    d.shake = shake
    # A unique pixel in the world surface must appear exactly where
    # world_to_screen says, and screen_to_world must invert it.
    app.wr.surf.fill((0, 0, 0))
    app.wr.surf.set_at((100, 50), (255, 0, 255))
    app.wr.present(app.screen, d)
    sx, sy = d.world_to_screen(100.5, 50.5)
    assert app.screen.get_at((int(sx), int(sy)))[:3] == (255, 0, 255)
    wx, wy = d.screen_to_world(sx, sy)
    assert (wx, wy) == pytest.approx((100.5, 50.5))
    # The aim the simulation receives uses the same transform.
    app.mouse = (int(sx), int(sy))
    aim = app.make_input().aim
    assert aim == pytest.approx(d.screen_to_world(int(sx), int(sy)))
    assert run.world is not None


def test_ui_hit_testing_uses_the_same_transform(app):
    app.set_window_size(1920, 1080)
    frames(app, 1, [key(pygame.K_RETURN)])
    frames(app, 1, [key(pygame.K_1), key(pygame.K_RETURN)])
    assert app.scene == "loadout"
    r = app.disp.ui_rect(330, 302, 160, 22)                    # "Begin Expedition"
    frames(app, 1)
    frames(app, 1, [click(r.center)])
    assert app.scene == "play"


def test_press_on_short_frame_is_not_lost(app):
    """Review R-03: an edge press must survive frames that run no sim step."""
    run = to_play(app)
    app.accum = 0.0
    frames(app, 1, [click((640, 360))], dt=C.SIM_DT / 3)
    assert app.pending["press"][0] is True          # no step yet: still pending
    assert run.world.player.action is None
    frames(app, 1, dt=C.SIM_DT)                     # one step consumes it
    assert app.pending["press"][0] is False
    p = run.world.player
    assert p.action is not None or p.buffer is not None


def _force(run, phase):
    if phase == "reward":
        run.rewards = generate_rewards(run.build, run.rng, 3, require_fusion=True)
        run.phase = "reward"
    elif phase == "rank_up":
        info = COVENANT_INFO[run.build.covenant]
        run.rank_info = (1, *info["ranks"][1])
        run._after_rank = "explore"
        run.phase = "rank_up"
    elif phase in ("shop", "forge"):
        run.build.gold = 80
        run.enter_room(3)
        run.phase = phase
    elif phase == "relic":
        it = Item("relic_champion", (run.build.items[0].primary,), source="relic")
        pk = Pickup("relic", 300, 200, 0, ("champion", it), label="relic", auto=False)
        run.world.pickups.append(pk)
        run.relic = pk
        run.phase = "relic"


@pytest.mark.parametrize("phase", ["reward", "rank_up", "shop", "forge", "relic"])
def test_every_overlay_draws_and_closes(phase):
    a = App(seed=3)
    try:
        run = to_play(a, 3 if phase == "relic" else 0)
        _force(run, phase)
        frames(a, 3)
        assert a.scene == "play" and run.phase == phase
        # mouse-over every button once (hover rendering path)
        for r, _, _ in list(a.ui.buttons)[:12]:
            a.mouse = r.center
            frames(a, 1)
        if phase == "reward":
            frames(a, 1, [key(pygame.K_1)])
            assert run.phase == "explore"
        elif phase == "rank_up":
            frames(a, 1, [key(pygame.K_RETURN)])
            assert run.phase == "explore"
        elif phase in ("shop", "forge"):
            frames(a, 1, [key(pygame.K_DOWN)])
            frames(a, 1, [key(pygame.K_ESCAPE)])
            assert run.phase == "hub"
        else:
            frames(a, 1, [key(pygame.K_s)])          # stash the relic
            assert run.phase == "explore" and run.build.inventory
    finally:
        pygame.quit()


def test_shop_purchase_by_mouse(app):
    run = to_play(app)
    _force(run, "shop")
    frames(app, 2)
    enabled = [(r, act) for r, act, ok in app.ui.buttons if ok and act is not None]
    gold = run.build.gold
    bought = False
    for r, _ in enabled:
        frames(app, 1, [click(r.center)])
        if run.build.gold < gold:
            bought = True
            break
        frames(app, 1)
    assert bought, "no purchasable offer could be bought by clicking"


def test_forge_apply_by_keyboard(app):
    run = to_play(app)
    _force(run, "forge")
    frames(app, 2)
    from prototype import economy as E
    ops = E.forge_options(run.build, 0)
    k = next(i for i, (op, prob) in enumerate(ops) if prob is None)
    app.forge_sel = k
    gold = run.build.gold
    frames(app, 1, [key(pygame.K_RETURN)])
    assert run.build.gold < gold


def test_results_and_restart_reset_the_run(app):
    run = to_play(app, 1)
    run.build.gold = 99
    run.world.player.hp = 0
    run.world.defeated = True
    run.phase = "defeat"
    frames(app, 90)
    assert app.scene == "results"
    frames(app, 1, [key(pygame.K_r)])
    assert app.scene == "play" and app.run is not run
    assert app.run.room_index == 0 and app.run.build.gold == 0
    assert app.run.world.player.hp == app.run.build.max_hp
    assert app.run.build.covenant is Covenant.VEYRA


def test_feedback_events_produce_particles_and_never_crash(app):
    run = to_play(app)
    frames(app, 80)
    w = run.world
    e = next((e for e in w.enemies if e.hp > 0), None)
    if e is None:
        pytest.skip("no enemy on screen")
    e.spawn_timer = 0
    w.emit("rejected", target=e, elements=(e.affinity,), counter=e.affinity, act=None,
           x=e.x, y=e.y)
    w.emit("guarded", target=e, kind="guard", act=None, x=e.x, y=e.y)
    w.emit("hurt", amount=5, source=e)
    w.emit("stagger", target=e)
    frames(app, 2)
    assert app.wr.particles or app.wr.vignette > 0


def test_entry_point_headless():
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    proc = subprocess.run([sys.executable, "-m", "prototype", "--headless", "--frames", "30"],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_entry_point_autoplay_with_covenant():
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    proc = subprocess.run([sys.executable, "-m", "prototype", "--headless", "--autoplay",
                           "--covenant", "veyra", "--seed", "2", "--frames", "600"],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
