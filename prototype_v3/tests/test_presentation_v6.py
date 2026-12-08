"""PKG-006 presentation stabilization: focused checks for the five fixes.

1. missing / broken dungeon art falls back safely (whole folder, cracks only,
   Objects + fire, corrupt and undersized sheets) and the game still explores;
2. victory / defeat scenes keep their music, failed tracks are not reloaded
   every frame, the old song stops, a missing mixer is harmless;
3. decoration layout is identical across PYTHONHASHSEED values;
4. no decorative chests or coins, and decorations keep clear of NPCs,
   huts, exit, spawn, treasure and encounter markers;
5. credits name the contributors and asset authors and fit the screen;
   prototype_v3/LICENSES.md (where Chris's Bounty commit 7e9c289 moved the
   licence record) lists every shipped dungeon sheet, icon and track.

Nothing here changes combat, maps or saves; it only draws and plays sound.
"""
from __future__ import annotations

import copy
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pytest

pygame = pytest.importorskip("pygame")

from prototype_v3 import content, decor, music, tileset  # noqa: E402
from prototype_v3 import config as C  # noqa: E402
from prototype_v3.campaign import HUB_DATA, WARDEN_POS, Campaign  # noqa: E402
from prototype_v3.game import GameState  # noqa: E402
from prototype_v3.sim import Command  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "prototype_v3"
REAL_DUNGEON = tileset.FOLDER
SHEETS = ("walls_floor", "decorative_cracks_floor", "Objects", "fire_animation")
ALL_MAPS = [HUB_DATA] + list(content.floors())


@pytest.fixture(autouse=True)
def display(tmp_path, monkeypatch):
    """A tiny hidden window (convert_alpha needs one) and clean picture caches."""
    monkeypatch.setenv("CROWN_SAVE_DIR", str(tmp_path / "save"))
    pygame.display.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((8, 8))
    decor.reset()
    yield
    decor.reset()


def dungeon(tmp_path, monkeypatch, keep=SHEETS, replace=None) -> Path:
    """Point tileset at a copy of the dungeon folder holding only `keep`.

    `replace` maps a sheet name to raw bytes or a pygame Surface to write
    in its place (corrupt or undersized files).
    """
    folder = tmp_path / "dungeon"
    folder.mkdir()
    for name in keep:
        shutil.copy(REAL_DUNGEON / f"{name}.png", folder / f"{name}.png")
    for name, data in (replace or {}).items():
        target = folder / f"{name}.png"
        if isinstance(data, bytes):
            target.write_bytes(data)
        else:
            pygame.image.save(data, str(target))
    monkeypatch.setattr(tileset, "FOLDER", folder)
    decor.reset()
    return folder


def cropped(name: str, w: int, h: int) -> pygame.Surface:
    """The top-left w x h of a real sheet: a valid picture that is too small."""
    full = pygame.image.load(str(REAL_DUNGEON / f"{name}.png"))
    piece = pygame.Surface((w, h), pygame.SRCALPHA)
    piece.blit(full, (0, 0), (0, 0, w, h))
    return piece


def renderer():
    from prototype_v3.campaign_render import CampaignRenderer
    from prototype_v3.sprite_assets import AssetPack
    return CampaignRenderer(AssetPack())


def plain_bytes(r, m) -> bytes:
    w, h = m["size"]
    rects = [(0, 0, w, 16), (0, h - 16, w, 16), (0, 0, 16, h), (w - 16, 0, 16, h)]
    rects += [tuple(o) for o in m.get("obstacles", [])]
    return pygame.image.tobytes(r._plain_background(w, h, m.get("theme", "slate"), rects), "RGB")


def explore_every_map(r) -> None:
    """Enter the hub and every floor, walk a little and draw each step."""
    c = Campaign(GameState.new("kharos", seed=3))
    c.script.clear()
    for floor in [-1] + list(range(len(content.floors()))):
        c.enter_map(floor)
        c.script.clear()
        canvas = pygame.Surface(tuple(c.map["size"]))
        for _ in range(3):
            c.player.x += 4
            c.update(C.SIM_DT, Command())
            c.script.clear()
            r.update(C.SIM_DT, c.world)
            r.draw_campaign(canvas, c, (0, 0))


# =================================================================== fix 1
def test_full_art_still_draws_tiled_maps_with_decor():
    r = renderer()
    assert tileset.available()
    counts = []
    for m in ALL_MAPS:
        bg = r.background(m)
        assert bg.get_size() == tuple(m["size"])
        props, fires = decor.build(m, r._keep_clear(m))
        counts.append(len(props) + len(fires))
        assert pygame.image.tobytes(bg, "RGB") != plain_bytes(r, m)   # tiles, not rectangles
    assert sum(counts) > 0


def test_missing_dungeon_folder_uses_plain_background(tmp_path, monkeypatch):
    monkeypatch.setattr(tileset, "FOLDER", tmp_path / "nowhere")
    decor.reset()
    r = renderer()
    assert not tileset.available()
    for m in ALL_MAPS:
        assert decor.build(m, r._keep_clear(m)) == ([], [])
        bg = r.background(m)
        assert pygame.image.tobytes(bg, "RGB") == plain_bytes(r, m)
        assert r.fires == []
    explore_every_map(r)


def test_missing_cracks_only_keeps_tiles_and_decor_layout(tmp_path, monkeypatch):
    full = {}
    r = renderer()
    for m in ALL_MAPS:
        props, fires = decor.build(m, r._keep_clear(m))
        full[m["id"]] = ([(x, y) for _, x, y in props], fires)
    dungeon(tmp_path, monkeypatch, keep=("walls_floor", "Objects", "fire_animation"))
    r = renderer()
    assert tileset.available()
    for m in ALL_MAPS:
        bg = r.background(m)                       # used to crash: blit(None)
        assert pygame.image.tobytes(bg, "RGB") != plain_bytes(r, m)
        props, fires = decor.build(m, r._keep_clear(m))
        assert ([(x, y) for _, x, y in props], fires) == full[m["id"]]
    explore_every_map(r)


def test_missing_objects_and_fire_draws_bare_tiled_rooms(tmp_path, monkeypatch):
    dungeon(tmp_path, monkeypatch, keep=("walls_floor", "decorative_cracks_floor"))
    r = renderer()
    assert tileset.available()
    for m in ALL_MAPS:
        assert decor.build(m, r._keep_clear(m)) == ([], [])
        r.background(m)
        assert r.fires == []
    assert decor.fire_picture(decor.FIRE_TORCH, 0.3) is None
    explore_every_map(r)


@pytest.mark.parametrize("bad", [b"this is not a png", b"",
                                 "undersized"])
def test_invalid_primary_sheet_uses_plain_background(tmp_path, monkeypatch, bad):
    data = cropped("walls_floor", 48, 48) if bad == "undersized" else bad
    dungeon(tmp_path, monkeypatch, replace={"walls_floor": data})
    r = renderer()
    assert not tileset.available()
    for m in ALL_MAPS:
        bg = r.background(m)
        assert pygame.image.tobytes(bg, "RGB") == plain_bytes(r, m)
    explore_every_map(r)


def test_undersized_or_corrupt_optional_sheets_are_skipped(tmp_path, monkeypatch):
    dungeon(tmp_path, monkeypatch, replace={
        "decorative_cracks_floor": b"\x89PNG broken",
        "Objects": cropped("Objects", 64, 48),                 # holds none of our props
        "fire_animation": cropped("fire_animation", 44, 48),   # one frame of one fire
    })
    r = renderer()
    assert tileset.available()
    assert tileset.decal(random.Random(1)) is None
    assert tileset.region("Objects", 300, 0, 32, 32) is None
    assert tileset.region("Objects", -16, 0, 16, 16) is None
    assert decor.fire_picture(0, 0.0) is not None                 # the one frame that exists
    assert decor.fire_picture(decor.FIRE_TORCH, 0.0) is None      # past the edge
    for m in ALL_MAPS:
        props, fires = decor.build(m, r._keep_clear(m))
        assert props == [] and fires == []
        r.background(m)
    explore_every_map(r)


def test_app_launches_and_explores_without_dungeon_art(tmp_path, monkeypatch):
    monkeypatch.setattr(tileset, "FOLDER", tmp_path / "nowhere")
    decor.reset()
    from prototype_v3.campaign_app import CampaignApp
    app = CampaignApp(seed=1)
    app.frame(1 / 60, [])
    assert app.scene == "home"
    enter = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="")
    app.frame(1 / 60, [enter])
    app.frame(1 / 60, [enter])
    c = app.camp
    for _ in range(200):
        if not c.busy:
            break
        app.frame(1 / 60, [enter])
    x0 = c.player.x
    right = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, mod=0, unicode="")
    app.frame(1 / 60, [right])
    for _ in range(20):
        app.frame(1 / 60, [])
    assert app.scene == "play" and c.player.x > x0
    assert app.renderer.fires == []


# =================================================================== fix 2
class FakeMusic:
    """Stands in for pygame.mixer.music and records what the game asked for."""

    def __init__(self, broken=()):
        self.broken = set(broken)
        self.loads, self.plays, self.stops, self.volumes = [], 0, 0, []
        self.current = None

    def load(self, path):
        name = Path(path).name
        self.loads.append(name)
        if name in self.broken:
            raise pygame.error(f"cannot load {name}")
        self.current = name

    def play(self, loops=0):
        self.plays += 1

    def stop(self):
        self.stops += 1
        self.current = None

    def set_volume(self, v):
        self.volumes.append(v)


@pytest.fixture
def fake_mixer(monkeypatch):
    fake = FakeMusic()
    monkeypatch.setattr(pygame.mixer, "music", fake)
    monkeypatch.setattr(pygame.mixer, "init", lambda *a, **k: None)
    music.start(True, music.DEFAULT_VOLUME)
    yield fake
    music.stop()


def test_track_list_defaults_and_volume_unchanged():
    assert music.DEFAULT_VOLUME == 45
    assert music.TRACKS == {
        "menu": ["menu.ogg"], "hub": ["hub.ogg"], "explore": ["explore.ogg"],
        "shop": ["shop.ogg"], "battle": ["battle1.ogg", "battle2.ogg", "battle3.ogg"],
        "final": ["final.ogg"], "credits": ["credits.ogg"], "victory": ["victory.ogg"],
        "defeat": ["defeat.ogg"], "training": ["training.ogg"]}
    for files in music.TRACKS.values():
        for name in files:
            assert (music.FOLDER / name).is_file(), name


def test_same_situation_does_not_restart(fake_mixer):
    for _ in range(120):
        music.play("menu")
    assert fake_mixer.loads == ["menu.ogg"] and fake_mixer.plays == 1
    music.play("hub")
    music.play("hub")
    assert fake_mixer.loads == ["menu.ogg", "hub.ogg"] and fake_mixer.plays == 2


def test_missing_track_is_tried_once_and_stops_the_old_song(fake_mixer):
    fake_mixer.broken = {"victory.ogg"}
    music.play("explore")
    assert fake_mixer.current == "explore.ogg"
    for _ in range(300):                                  # five seconds of frames
        music.play("victory")
    assert fake_mixer.loads.count("victory.ogg") == 1
    assert fake_mixer.current is None                     # no stale explore theme
    # leaving and coming back does not read the bad file again ...
    music.play("menu")
    music.play("victory")
    assert fake_mixer.loads.count("victory.ogg") == 1 and fake_mixer.current is None
    # ... until music is switched back on in Settings
    music.set_enabled(False)
    music.set_enabled(True)
    fake_mixer.broken = set()
    music.play("victory")
    assert fake_mixer.loads.count("victory.ogg") == 2 and fake_mixer.current == "victory.ogg"


def test_one_bad_battle_theme_falls_back_to_another(fake_mixer):
    fake_mixer.broken = {"battle1.ogg", "battle2.ogg"}
    for _ in range(30):
        music.play("battle")
    assert fake_mixer.current == "battle3.ogg"
    assert len(fake_mixer.loads) <= 3


def test_disabled_music_plays_nothing_and_volume_clamps(fake_mixer):
    music.set_enabled(False)
    music.play("menu")
    assert fake_mixer.loads == []
    music.set_volume(250)
    assert music.volume() == 100
    music.set_volume(-5)
    assert music.volume() == 0 and fake_mixer.volumes[-1] == 0.0
    music.set_enabled(True)
    music.play("menu")
    assert fake_mixer.loads == ["menu.ogg"]


def test_music_survives_missing_or_lost_mixer(monkeypatch):
    def no_device(*a, **k):
        raise pygame.error("no audio device")
    monkeypatch.setattr(pygame.mixer, "init", no_device)
    music.start(True, 60)
    for _ in range(10):
        music.play("battle")
    music.set_volume(30)
    music.set_enabled(False)
    music.set_enabled(True)
    music.stop()
    assert music.volume() == 30

    class Gone(FakeMusic):
        def stop(self):
            raise pygame.error("mixer not initialized")

        def set_volume(self, v):
            raise pygame.error("mixer not initialized")
    monkeypatch.setattr(pygame.mixer, "music", Gone(broken={"menu.ogg"}))
    monkeypatch.setattr(pygame.mixer, "init", lambda *a, **k: None)
    music.start(True, 45)
    music.play("menu")                 # load fails, stop fails: still no crash
    music.set_volume(10)
    music.set_enabled(False)
    music.stop()


def test_real_mixer_with_missing_and_corrupt_files(tmp_path, monkeypatch):
    try:
        pygame.mixer.init()
    except pygame.error:
        pytest.skip("no audio device, even the dummy driver")
    folder = tmp_path / "music"
    folder.mkdir()
    (folder / "menu.ogg").write_bytes(b"OggS but not really a song" * 8)
    monkeypatch.setattr(music, "FOLDER", folder)
    music.start(True, 45)
    for _ in range(60):
        music.play("menu")          # corrupt
        music.play("menu")
    assert music._failed == "menu" and "menu.ogg" in music._bad_files
    for _ in range(60):
        music.play("hub")           # missing
    assert music._failed == "hub" and "hub.ogg" in music._bad_files
    music.stop()


def _app_with_fake_mixer(monkeypatch):
    fake = FakeMusic()
    monkeypatch.setattr(pygame.mixer, "music", fake)
    monkeypatch.setattr(pygame.mixer, "init", lambda *a, **k: None)
    from prototype_v3.campaign_app import CampaignApp
    return CampaignApp(seed=1), fake


def test_music_for_every_scene(monkeypatch):
    app, fake = _app_with_fake_mixer(monkeypatch)
    app.frame(1 / 60, [])
    assert app.current_music() == "menu" and fake.current == "menu.ogg"
    app.scene = "settings"
    assert app.current_music() == "menu"
    app.scene = "credits"
    assert app.current_music() == "credits"
    app.scene = "training"
    assert app.current_music() == "training"

    app.camp = c = Campaign(GameState.new("kharos", seed=2))
    c.script.clear()
    app.scene = "play"
    assert app.current_music() == "hub"
    hut = HUB_DATA["huts"][0]
    app.menu = dict(kind="store", hut=hut, sel=0, act=0, confirm=None, msg="")
    assert app.current_music() == "shop"
    app.menu = None
    c.enter_map(0)
    c.script.clear()
    assert app.current_music() == "explore"
    c.mode = "encounter"
    assert app.current_music() == "battle"
    c.enter_map(len(content.floors()) - 1)
    c.script.clear()
    c.mode = "encounter"
    assert c.map["kind"] == "divine" and app.current_music() == "final"
    c.mode = "defeat"
    assert app.current_music() == "defeat"           # dialogue still running in play

    # The actual end screens are separate scenes, and keep their music.
    c.state.final_god = content.campaign()["finale"]["default_unblessed"]
    c.mode = "victory"
    app.scene = "victory"
    assert app.current_music() == "victory"
    app.frame(1 / 60, [])
    assert fake.current == "victory.ogg"
    loads = len(fake.loads)
    for _ in range(30):
        app.frame(1 / 60, [])
    assert len(fake.loads) == loads                  # not restarted every frame
    c.mode = "defeat"
    app.scene = "defeat"
    assert app.current_music() == "defeat"
    app.frame(1 / 60, [])
    assert fake.current == "defeat.ogg"
    app.camp = None
    app.scene = "victory"
    assert app.current_music() == "victory"
    app.scene = "home"
    assert app.current_music() == "menu"


def test_settings_slider_and_toggle_persist(monkeypatch, tmp_path):
    from prototype_v3 import game
    app, fake = _app_with_fake_mixer(monkeypatch)
    app.scene, app.sel = "settings", 0
    rows = app.setting_rows()
    vol = [i for i, r in enumerate(rows) if r[1] == "music_volume"][0]
    tog = [i for i, r in enumerate(rows) if r[1] == "music"][0]
    app.sel = vol

    def key(k):
        return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="")
    start = int(app.settings.get("music_volume", 45))
    for k in (pygame.K_RIGHT, pygame.K_d, pygame.K_LEFT, pygame.K_a, pygame.K_RIGHT):
        app.event_settings(key(k))
    assert app.settings["music_volume"] == start + 5 == music.volume()
    assert game.read_settings()["music_volume"] == start + 5
    app.sel = tog
    app.event_settings(key(pygame.K_RETURN))
    assert app.settings["music"] is False and music._enabled is False
    app.event_settings(key(pygame.K_RETURN))
    assert app.settings["music"] is True and music._enabled is True
    app.event_settings(key(pygame.K_ESCAPE))
    assert game.read_settings()["music"] is True


# =================================================================== fix 3
LAYOUT_SCRIPT = r"""
import hashlib, json, os, sys
os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame
pygame.display.init(); pygame.display.set_mode((8, 8))
from prototype_v3 import content, decor
from prototype_v3.campaign import HUB_DATA
from prototype_v3.campaign_render import CampaignRenderer
from prototype_v3.sprite_assets import AssetPack
r = CampaignRenderer(AssetPack())
out = {}
for m in [HUB_DATA] + list(content.floors()):
    props, fires = decor.build(m, r._keep_clear(m))
    bg = r.background(m)
    out[m["id"]] = {
        "props": [[x, y, hashlib.blake2s(pygame.image.tobytes(p, "RGBA")).hexdigest()[:12]]
                  for p, x, y in props],
        "fires": [list(f) for f in fires],
        "background": hashlib.blake2s(pygame.image.tobytes(bg, "RGB")).hexdigest(),
    }
print(json.dumps(out, sort_keys=True))
"""


def test_decor_and_floor_identical_across_hash_seeds():
    results = []
    for seed in ("0", "1", "4242"):
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=str(ROOT))
        done = subprocess.run([sys.executable, "-c", LAYOUT_SCRIPT], cwd=str(ROOT), env=env,
                              capture_output=True, text=True, timeout=240)
        assert done.returncode == 0, done.stderr[-2000:]
        results.append(json.loads(done.stdout.strip().splitlines()[-1]))
    assert results[0] == results[1] == results[2]
    layouts = {json.dumps(v["props"]) for v in results[0].values()}
    assert len(layouts) > 1                       # different maps, different rooms
    assert sum(len(v["props"]) for v in results[0].values()) > 0


def test_stable_seed_is_canonical_and_leaves_game_rng_alone(fake_mixer):
    assert tileset.stable_seed("decor", "vault", [960, 640]) == \
        tileset.stable_seed("decor", "vault", (960, 640))
    assert tileset.stable_seed("decor", "vault", [960, 640]) != \
        tileset.stable_seed("decor", "refuge", [960, 640])
    random.seed(99)
    before = random.getstate()
    r = renderer()
    for m in ALL_MAPS:
        decor.build(m, r._keep_clear(m))
        r.background(m)
    for s in ("battle", "menu", "battle", "victory"):
        music.play(s)
    assert random.getstate() == before


# =================================================================== fix 4
# Cells of Objects.png that hold chests, keys and gold (see the sheet).
REWARD_CELLS = ({(c, r) for c in range(8, 16) for r in range(0, 4)}
                | {(16, 3), (17, 3), (18, 5), (19, 5), (3, 0), (4, 0)})


def test_no_decorative_chests_or_coins():
    for sheet, col, row, w, h in decor.WALL_PROPS + decor.FLOOR_PROPS:
        cells = {(col + dx, row + dy) for dx in range(w) for dy in range(h)}
        assert sheet == "Objects" and not cells & REWARD_CELLS, (col, row)
    assert "chest" not in decor.__doc__.split("There are")[0]
    assert "coins" not in json.dumps(decor.FLOOR_PROPS)


def test_decor_keeps_clear_of_npcs_and_markers_and_changes_no_map():
    r = renderer()
    hub_points = r._keep_clear(HUB_DATA)
    ax, ay = content.campaign()["hub"]["archivist"]
    assert (ax, ay) in hub_points and (ax + 90, ay - 140) in hub_points
    divine = [m for m in content.floors() if m.get("kind") == "divine"][0]
    assert tuple(WARDEN_POS) in r._keep_clear(divine)
    margin = decor.PICTURE_CLEAR
    for m in ALL_MAPS:
        before = copy.deepcopy(m)
        points = r._keep_clear(m)
        must = [tuple(m["exit"]), tuple(m.get("spawn", (0, 0)))]
        must += [tuple(t["position"]) for t in m.get("treasures", [])]
        must += [tuple(h["position"]) for h in m.get("huts", [])]
        for enc in m.get("encounters", []):
            x, y, zw, zh = enc["zone"]
            must.append((x + zw / 2, y + zh / 2))
        assert set(must) <= set(points)
        props, fires = decor.build(m, points)
        rects = [(x, y, p.get_width(), p.get_height()) for p, x, y in props]
        rects += [(fx - decor.FIRE_W // 2, fy - decor.FIRE_H + 10, decor.FIRE_W, decor.FIRE_H)
                  for _, fx, fy in fires]
        for x, y, w, h in rects:
            for px, py in points:
                assert not (x - margin < px < x + w + margin
                            and y - margin < py < y + h + margin), (m["id"], (x, y), (px, py))
        assert m == before                                  # no geometry, loot or zones touched


# =================================================================== fix 5
def test_credits_name_everyone_and_fit_the_screen(monkeypatch):
    app, _ = _app_with_fake_mixer(monkeypatch)
    rows = app.credits_layout()
    text = " ".join(r[0] for r in rows)
    for line in content.story()["credits"]:
        assert line in [r[0] for r in rows]
    for name in ("Chris Martinez", "Acor1n", "Kurusu", "UI polish", "aiming", "healing",
                 "training", "Glionox", "CraftPix / Free Game Assets", "xDeviruchi",
                 "Marllon Silva",
                 "ChatGPT", "Claude", "owner direction", "LICENSES.md",
                 "prototype_v3/LICENSES.md"):
        assert name in text, name
    ui = app.ui
    for ln, x, y, size, _, align in rows:
        w = ui.width(ln, size)
        left = x - w / 2 if align == "center" else x
        assert 0 <= left and left + w <= 640, ln
        assert y + size * 1.25 <= 338, ln                   # above the "back" hint
    app.scene = "credits"
    app.frame(1 / 60, [])


def third_party_licenses() -> str:
    """The third-party asset record.

    It lives in prototype_v3/LICENSES.md since Chris's Bounty commit 7e9c289
    (cherry-picked here); a root LICENSES.md is read too if one comes back.
    """
    files = (ROOT / "LICENSES.md", PKG / "LICENSES.md")
    return "\n".join(f.read_text(encoding="utf-8") for f in files if f.is_file())


def test_licenses_list_every_shipped_asset_file():
    assert (PKG / "LICENSES.md").is_file()
    text = third_party_licenses()
    for author in ("Glionox", "CraftPix / Free Game Assets", "xDeviruchi", "Marllon Silva"):
        assert author in text
    assert "two sheets" not in text                      # the inventory says four
    for folder, pattern in (("dungeon", "*.png"), ("items", "*.png"), ("music", "*.ogg")):
        for f in sorted((PKG / "assets" / folder).glob(pattern)):
            assert f"`{f.name}`" in text, f.name
