"""PKG-002 enemy groups: essential functional checks (not balance).

Test-only shortcuts (identified where used): setting enemy HP to 0 to resolve an
encounter through the ordinary KO/winner path, and placing fighters directly.
`test_real_group_combat_smoke` uses no shortcut.
"""
from __future__ import annotations

import math
import os

import pytest

from prototype_v3 import config as C
from prototype_v3 import content, game, gear, groups
from prototype_v3.campaign import Campaign
from prototype_v3.game import GameState
from prototype_v3.geometry import circle_rect_overlap
from prototype_v3.rival import RivalController
from prototype_v3.sim import Command
from prototype_v3.world import WorldArena, make_fighter

DT = C.SIM_DT


@pytest.fixture(autouse=True)
def save_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWN_SAVE_DIR", str(tmp_path))
    return tmp_path


def drain(c, pick=0):
    for _ in range(300):
        if not c.script:
            return
        e = c.script[0]
        if e[0] == "say":
            c.script.pop(0)
        elif e[0] == "choice":
            c.script.pop(0)
            e[2][min(pick, len(e[2]) - 1)][1]()
        else:
            c.update(DT, Command())


def group_encounters():
    out = []
    for i, m in enumerate(content.floors()):
        for enc in m.get("encounters", []):
            if groups.group_for(enc):
                out.append((i, enc))
    return out


def start(enc_id: str, route="kharos", seed=7, **state):
    i, enc = next((i, e) for i, e in group_encounters() if e["id"] == enc_id)
    st = GameState.new(route, seed=seed)
    st.floor = i
    for k, v in state.items():
        setattr(st, k, v)
    c = Campaign(st)
    drain(c)
    x, y, w, h = enc["zone"]
    c.safe_pos = (max(20, x - 12), y + h / 2)      # TEST-ONLY placement at the zone edge
    c.player.x, c.player.y = x + 4, y + h / 2
    c.update(DT, Command())
    drain(c)
    assert c.mode == "encounter" and c.is_group
    return c, enc


# ---------------------------------------------------------------- data
def test_data_valid_bounded_and_no_bosses():
    d = groups.data()
    ordinary = [e["id"] for m in content.floors() for e in m.get("encounters", [])
                if not e.get("boss") and not e.get("final")]
    assert set(d["encounters"]) == set(ordinary)          # every ordinary encounter, no boss
    for eid, g in d["encounters"].items():
        n = sum(m["count"] for m in g["members"])
        assert 3 <= n <= d["limits"]["max_total"]
    bad = {"limits": d["limits"], "tiers": d["tiers"],
           "encounters": {"vault_bastion": {"members": [{"enemy": "sentinel", "count": 1,
                                                          "tier": "normal"}]}}}
    with pytest.raises(ValueError):
        groups.validate(bad)


def test_tiers_and_fallback():
    n = groups.make_enemy("sentinel", "normal", 0, 0)
    e = groups.make_enemy("stone_duelist", "elite", 0, 0)
    assert n.max_hp == pytest.approx(55 * 0.4) and not n.elite
    assert e.max_hp == 65 and e.elite and e.name.startswith("Elite")
    assert groups.group_for({"id": "custom_room"}) is None          # legacy single rival
    assert groups.group_for({"id": "vault_bastion", "boss": True}) is None


# ---------------------------------------------------------------- spawning
@pytest.mark.parametrize("enc_id", [e["id"] for _, e in group_encounters()])
def test_spawns_legal_on_every_ordinary_zone(enc_id):
    c, enc = start(enc_id)
    w = c.world
    total = sum(m["count"] for m in groups.group_for(enc))
    assert c.group_total == total and len(w.enemies) + len(c.pending) == total
    assert len(w.enemies) <= groups.data()["limits"]["max_alive"]
    fids = [f.fid for f in w.fighters]
    assert len(fids) == len(set(fids))
    zx, zy, zw, zh = enc["zone"]
    solids = w.walls + w.obstacles
    for f in w.enemies:
        assert zx < f.x < zx + zw and zy < f.y < zy + zh
        assert not any(circle_rect_overlap(f.x, f.y, f.collider, r) for r in solids)
        assert math.hypot(f.x - c.player.x, f.y - c.player.y) >= groups.SPAWN_PLAYER_MIN
    live = w.fighters
    for i in range(len(live)):
        for j in range(i + 1, len(live)):
            a, b = live[i], live[j]
            assert math.hypot(a.x - b.x, a.y - b.y) >= a.collider + b.collider


def test_spawn_deterministic():
    a, _ = start("court_ring", seed=3)
    b, _ = start("court_ring", seed=3)
    assert [(f.x, f.y) for f in a.world.enemies] == [(f.x, f.y) for f in b.world.enemies]


# ---------------------------------------------------------------- combat rules
def group_arena(n=3, weapon="heavy"):
    p = make_fighter(0, 0, "P", gear.build_loadout(weapon), 300, 300)
    w = WorldArena((960, 640), [], p)
    foes = [make_fighter(1, 1, f"E{i}", gear.build_loadout("swift"), 330, 290 + i * 18)
            for i in range(n)]
    w.begin_group(foes, (100, 100, 700, 400))
    return w, p, foes


def test_multi_target_melee_and_glyph():
    w, p, foes = group_arena(2)
    foes[0].x, foes[0].y = 340, 292
    foes[1].x, foes[1].y = 340, 312
    hit = set()
    for i in range(int(1.0 / DT)):
        w.step(DT, {0: Command(aim=(400, 302), attack=(i == 0))})
        hit |= {e["fighter"].fid for e in w.drain_events() if e.kind == "hit"}
    assert hit == {foes[0].fid, foes[1].fid}                # one sweep, both targets once
    w, p, foes = group_arena(3)
    p.loadout = gear.build_loadout("swift", "kite", ("glyph", "bolt"))
    for f in foes:
        f.x, f.y = 420 + f.fid * 4, 300 + (f.fid - 2) * 14
    for i in range(int(1.5 / DT)):
        w.step(DT, {0: Command(aim=(424, 300), spell=(i == 0, False))})
    assert all(f.hp < f.max_hp for f in foes)


def test_bolt_stops_at_first_target_and_no_friendly_fire():
    w, p, foes = group_arena(2)
    p.loadout = gear.build_loadout("swift", "kite", ("bolt", "glyph"))
    foes[0].x, foes[0].y = 380, 300
    foes[1].x, foes[1].y = 420, 300
    for i in range(int(0.9 / DT)):
        w.step(DT, {0: Command(aim=(500, 300), spell=(i == 0, False))})
    assert foes[0].hp < foes[0].max_hp and foes[1].hp == foes[1].max_hp
    # enemies attacking through each other never hurt allies
    w, p, foes = group_arena(3)
    ctrls = {f.fid: RivalController(f.fid, f.fid, "berserker") for f in foes}
    for _ in range(int(6 / DT)):
        cmds = {fid: c.command(w.view(fid), DT) for fid, c in ctrls.items()
                if any(f.fid == fid for f in w.enemies)}
        w.step(DT, cmds)
        for e in w.drain_events():
            if e.kind == "hit":
                assert e["attacker"].team != e["fighter"].team
        if w.done:
            break


def test_pair_separation_and_ko_cleanup():
    w, p, foes = group_arena(3)
    for f in foes:
        f.x, f.y = 400, 300                                 # TEST-ONLY overlap
    w.step(DT, {})
    for i in range(3):
        for j in range(i + 1, 3):
            a, b = foes[i], foes[j]
            assert math.hypot(a.x - b.x, a.y - b.y) > 1.0
    for _ in range(40):
        w.step(DT, {})
    for i in range(3):
        for j in range(i + 1, 3):
            a, b = foes[i], foes[j]
            assert math.hypot(a.x - b.x, a.y - b.y) >= a.collider + b.collider - 0.5
    dead = foes[0]
    dead.action = None
    from prototype_v3.sim import Bolt
    w.bolts.append(Bolt(dead, gear.ECHO_ORB, 500, 300, 0, 0, 1.0))
    w.resolve_hit(p, dead, "weapon", 999, 0, p.x, p.y)
    w.step(DT, {})
    assert dead not in w.fighters and not any(b.owner is dead for b in w.bolts)
    assert w.winner is None and len(w.enemies) == 2


def test_attack_budget_limits_commitments():
    c, enc = start("court_ring")
    peak = 0
    for _ in range(int(12 / DT)):
        c.player.hp = c.player.max_hp                       # TEST-ONLY: keep the player up
        c.update(DT, Command())
        drain(c)
        peak = max(peak, sum(1 for f in c.world.enemies if groups.committed(f)))
        if c.mode != "encounter":
            break
    assert 1 <= peak <= groups.ATTACK_SLOTS


# ---------------------------------------------------------------- lifecycle
def kill_all(c):
    for _ in range(12):
        if c.mode != "encounter":
            return
        for f in c.world.enemies:
            f.hp, f.ko = 0.0, True                          # TEST-ONLY win injection
        c.player.hp = c.player.max_hp
        c.update(DT, Command())
        drain(c)


def test_waves_and_reward_once(monkeypatch):
    lim = dict(groups.data()["limits"], max_alive=2)
    monkeypatch.setitem(groups.data(), "limits", lim)
    c, enc = start("court_ring")
    assert len(c.world.enemies) == 2 and len(c.pending) == 5
    spawned = set()
    gold = c.state.gold
    for _ in range(12):
        spawned |= {id(f) for f in c.world.enemies}
        if c.mode != "encounter":
            break
        assert len(c.world.enemies) <= 2
        for f in c.world.enemies[:1]:
            f.hp, f.ko = 0.0, True                          # TEST-ONLY, one foe at a time
        c.update(DT, Command())
        drain(c)
        assert c.mode == "encounter" or not c.pending
    kill_all(c)
    assert c.mode == "explore" and c.world.next_fid - 1 == 7      # 7 unique fids
    assert c.state.gold == gold + enc["gold"] and c.state.cleared.count(enc["id"]) == 1
    c.player.x, c.player.y = enc["zone"][0] + 50, enc["zone"][1] + 50
    c.update(DT, Command())
    assert c.mode == "explore"                              # never restarts


def test_simultaneous_loss_is_defeat_and_retry_restores():
    c, enc = start("vault_gate", carried_tonics=2)
    gold = c.state.gold
    for f in c.world.enemies:
        f.hp, f.ko = 0.0, True                              # TEST-ONLY
    c.player.hp, c.player.ko = 0.0, True
    c.update(DT, Command())
    assert c.mode == "defeat" and c.state.gold == gold and enc["id"] not in c.state.cleared
    st = GameState.from_dict(c.checkpoint)
    assert st.carried_tonics == 2 and enc["id"] not in st.cleared
    c2 = Campaign(st)
    assert c2.mode == "explore" and not c2.world.enemies


def test_boss_stays_one_on_one():
    st = GameState.new("kharos", seed=1)
    st.floor = game.map_ids().index("bastion_arena")
    c = Campaign(st)
    drain(c)
    enc = c.map["encounters"][0]
    x, y, w, h = enc["zone"]
    c.player.x, c.player.y = x + 10, y + h / 2
    c.update(DT, Command())
    drain(c)
    assert c.mode == "encounter" and not c.is_group
    assert len(c.world.enemies) == 1 and c.world.director is not None
    assert c.world.rival.collider == 22
    c.world.rival.hp = 60
    evs = []
    for _ in range(3):
        c.update(DT, Command())
        evs += c.frame_events
        drain(c)
    assert sum(e.kind == "phase" for e in evs) == 1


def test_heal_interrupted_in_group():
    """Chris's PKG-001 rule still holds with several foes: real damage stops the heal."""
    c, enc = start("vault_hall", carried_tonics=1)
    c.player.hp = 40
    ok, _ = c.use_tonic()
    assert ok and c.regen > 0
    took = False
    for _ in range(int(6 / DT)):
        before = c.player.hp
        c.update(DT, Command())
        drain(c)
        if c.player.hp < before - 1e-6:
            took = True
            break
    assert took and c.regen == 0.0


def test_real_group_combat_smoke():
    """No shortcuts: the player is driven by the AI pilot through the real Command path."""
    c, enc = start("vault_gate")
    pilot = RivalController(0, seed=4, personality="duelist")
    hits_by = set()
    peak_effects = 0
    for _ in range(int(120 / DT)):
        c.update(DT, pilot.command(c.world.view(0), DT))
        for e in c.frame_events:
            if e.kind == "hit":
                hits_by.add(e["attacker"].fid)
        w = c.world
        peak_effects = max(peak_effects, len(w.bolts) + len(w.glyphs) + len(w.swings))
        drain(c)
        if c.mode != "encounter":
            break
    assert len(hits_by) >= 2                     # the player and at least one foe landed hits
    assert peak_effects <= 30
    assert c.mode in ("explore", "defeat", "encounter")
    if c.mode == "explore":
        assert enc["id"] in c.state.cleared


def test_group_hud_and_training_headless():
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    pg = pytest.importorskip("pygame")
    from prototype_v3.campaign_app import CampaignApp
    app = CampaignApp(seed=1)
    c, enc = start("archive_pages", route="veyra")
    c.saver = app.saver
    app.start_campaign(c)
    for _ in range(5):
        app.frame(1 / 60, [])
    assert app.objective().startswith("Defeat all foes (")      # PKG-004 objective copy
    app.frame(1 / 60, [pg.event.Event(pg.KEYDOWN, key=pg.K_TAB, mod=0, unicode="")])
    assert app.overlay == "inventory"
    from prototype_v3.app import App
    lab = App(seed=1)
    lab.frame(1 / 60, [])
    assert lab.running
