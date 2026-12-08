"""V1 release essential functional checks (not balance).

Campaign coverage uses the REAL state transitions (map entry, zone trigger,
encounter start, Arena.step, encounter end, exits). The only mocked part is a
TEST-ONLY win injection: the rival's HP is set to 0 so the encounter resolves
through the ordinary KO/winner path. Real combat is checked separately.
"""
from __future__ import annotations

import json
import math
import os

import pytest

from prototype_v3 import config as C
from prototype_v3 import content, game, gear
from prototype_v3.campaign import Campaign
from prototype_v3.game import GameState
from prototype_v3.rival import RivalController
from prototype_v3.sim import Command
from prototype_v3.world import BossDirector, WorldArena, make_fighter

DT = C.SIM_DT


@pytest.fixture(autouse=True)
def save_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWN_SAVE_DIR", str(tmp_path))
    return tmp_path


def drain(c: Campaign, pick: int = 0) -> None:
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


def win_encounter(c: Campaign, enc: dict, pick: int = 0, warm: int = 30) -> None:
    x, y, w, h = enc["zone"]
    c.player.x, c.player.y = x + w / 2, y + h / 2
    c.update(DT, Command())
    drain(c, pick)
    assert c.mode == "encounter"
    for _ in range(warm):
        c.update(DT, Command())
        drain(c, pick)
    for _ in range(12):                            # PKG-002: every foe and every wave
        if c.mode != "encounter":
            break
        for r in c.world.enemies:
            r.hp, r.ko = 0.0, True                 # TEST-ONLY win injection
        c.player.hp = c.player.max_hp
        c.update(DT, Command())
        drain(c, pick)


def walk_exit(c: Campaign, pick: int = 0) -> None:
    ex, ey = c.map["exit"]
    before = c.state.floor
    c.player.x, c.player.y = ex - 30, ey
    for _ in range(200):
        c.update(DT, Command(move=(1.0, 0.0)))
        drain(c, pick)
        if c.state.floor != before:
            return


def play_through(route: str, pick: int = 0, optional: bool = False) -> Campaign:
    saves = []
    c = Campaign(GameState.new(route, seed=5), saver=lambda s: saves.append(s.to_dict()))
    drain(c)
    visited = [c.state.map_id]
    while c.mode != "victory":
        for enc in c.map.get("encounters", []):
            if enc["id"] in c.state.cleared or (not enc.get("required") and not optional):
                continue
            c.player.hp = c.player.max_hp
            win_encounter(c, enc, pick)
            if c.mode == "victory":
                break
            assert c.mode == "explore"
        if c.mode == "victory":
            break
        walk_exit(c, pick)
        assert c.state.map_id != visited[-1], f"stuck in {visited[-1]}"
        visited.append(c.state.map_id)
    c.visited, c.saves = visited, saves
    return c


@pytest.mark.parametrize("route", ["kharos", "veyra", "syth"])
def test_blessed_campaign_completes(route):
    c = play_through(route)
    assert c.visited == ["hub"] + game.map_ids()
    assert c.state.final_god == content.campaign()["finale"]["selection"][route]
    assert c.state.completed and c.state.rank == 2
    assert not any(r in c.state.claimed for r in gear.RELIC_IDS)      # blessed get rank only


@pytest.mark.parametrize("pick", [0, 1, 2])
def test_unblessed_final_choices_and_relics(pick):
    c = play_through("unblessed", pick=pick, optional=True)
    assert c.state.final_god == game.GODS[pick]
    assert c.state.completed and c.state.rank == 0
    if pick == 0:          # option 0 = claim
        assert {"bastion_shield", "champion_blade"} <= set(c.state.owned)
        assert "echo_tome" in c.state.learned
    else:                  # option 1+ = decline
        assert set(gear.RELIC_IDS) <= set(c.state.declined)
    golds = [x for x in c.state.claimed if x.startswith("gold:")]
    assert len(golds) == len(set(golds)) == 15        # every encounter rewarded exactly once


def test_exit_gated_until_required_cleared():
    c = Campaign(GameState.new("syth", seed=1))
    drain(c)
    walk_exit(c)
    assert c.state.map_id == "vault"
    walk_exit(c)
    assert c.state.map_id == "vault"                  # gate sentinel still required
    assert any("seal" in t[0] for t in c.toasts)


def test_real_combat_smoke():
    """Both sides driven by the real AI through the real encounter (no injection)."""
    c = Campaign(GameState.new("kharos", seed=2))
    drain(c)
    walk_exit(c)
    drain(c)
    enc = c.map["encounters"][0]
    x, y, w, h = enc["zone"]
    c.player.x, c.player.y = x + 20, y + h / 2
    c.update(DT, Command())
    drain(c)
    assert c.mode == "encounter"
    pilot = RivalController(0, seed=9, personality="duelist")
    kinds = set()
    for _ in range(int(90 / DT)):
        c.update(DT, pilot.command(c.world.view(0), DT))
        kinds |= {e.kind for e in c.frame_events}
        drain(c)
        if c.mode != "encounter":
            break
    assert {"attack_start", "hit"} <= kinds
    assert c.mode in ("explore", "defeat")
    if c.mode == "explore":
        assert enc["id"] in c.state.cleared
    else:
        assert enc["id"] not in c.state.cleared and "gold:vault_gate" not in c.state.claimed


def test_defeat_grants_nothing_and_checkpoint_restores():
    c = Campaign(GameState.new("veyra", seed=3))
    drain(c)
    walk_exit(c)
    drain(c)
    gold = c.state.gold
    enc = c.map["encounters"][0]
    x, y, w, h = enc["zone"]
    c.player.x, c.player.y = x + w / 2, y + h / 2
    c.update(DT, Command())
    drain(c)
    hp_before = c.checkpoint["hp"]
    c.player.hp, c.player.ko = 0.0, True
    c.update(DT, Command())
    assert c.mode == "defeat" and c.state.gold == gold and enc["id"] not in c.state.cleared
    st = GameState.from_dict(c.checkpoint)
    c2 = Campaign(st)
    assert c2.state.map_id == "vault" and c2.player.hp == hp_before and c2.mode == "explore"


# ---------------------------------------------------------------- equipment & effects
def arena_with(weapon="swift", rock="kite", spells=("bolt", "glyph"), runes=None, route=("unblessed", 0)):
    p = make_fighter(0, 0, "P", gear.build_loadout(weapon, rock, spells, runes), 300, 300)
    w = WorldArena((960, 640), [], p, covenant=route)
    r = make_fighter(1, 1, "R", gear.build_loadout("swift"), 420, 300)
    w.begin_encounter(r, (100, 100, 700, 400))
    return w, p, r


def run(w, cmd0=None, steps=1, cmd1=None):
    evs = []
    for i in range(steps):
        w.step(DT, {0: cmd0 if (cmd0 and i == 0) else Command(aim=(500, 300)),
                    1: cmd1 or Command()})
        evs += w.drain_events()
    return evs


def test_no_shield_guard_rejected_and_rock_actions():
    for rock in ("wall", "sling"):
        w, p, r = arena_with(rock=rock)
        for _ in range(30):
            w.step(DT, {0: Command(guard=True, aim=(500, 300))})
        assert not p.guarding and not p.loadout.can_guard
    w, p, r = arena_with(rock="wall")
    evs = run(w, Command(aim=(500, 300), spell=(False, False, True)), 60)
    assert len(w.barriers) == 1 and any(e.kind == "cast" for e in evs)
    # wall blocks the rival's line of sight / bolts through the shared solids
    assert w.barriers[0].rect in w.pillars
    run(w, steps=int(3.5 / DT))
    assert not w.barriers                              # finite lifetime
    # invalid placement (inside the rival) does not spend the cooldown
    w, p, r = arena_with(rock="wall")
    r.x, r.y = p.x + 30, p.y
    run(w, Command(aim=(500, 300), spell=(False, False, True)), 40)
    assert not w.barriers and p.spell_cd[2] == 0.0
    w, p, r = arena_with(rock="sling", runes={"sling": "orbit_rune"})
    run(w, Command(aim=(500, 300), spell=(False, False, True)), 30)
    assert len(w.bolts) == 2 and all(b.spell is gear.SLING for b in w.bolts)


@pytest.mark.parametrize("sid,check", [
    ("twin_wisp", lambda w: len(w.bolts) == 2),
    ("frost_ring", lambda w: len(w.glyphs) == 1),
    ("starfall", lambda w: len(w.glyphs) == 1 and w.glyphs[0].spell.radius == 44),
    ("echo_tome", lambda w: len(w.servants) == 1),
    ("bolt", lambda w: len(w.bolts) == 1),
])
def test_spells_cast(sid, check):
    w, p, r = arena_with(spells=(sid, "glyph"))
    r.x = 800   # out of the way
    run(w, Command(aim=(500, 300), spell=(True, False)), 60)
    assert check(w)


def test_servant_bounded_one_per_owner():
    w, p, r = arena_with(spells=("echo_tome", "glyph"))
    run(w, Command(aim=(500, 300), spell=(True, False)), 60)
    assert len(w.servants) == 1
    fired = 0
    for _ in range(int(4 / DT)):
        w.step(DT, {0: Command(aim=(500, 300))})
        fired += sum(1 for e in w.drain_events() if e.kind == "hit")
    assert not w.servants                              # faded
    assert all(b.owner is p for b in w.bolts)


def test_runes_change_moves():
    assert len(gear.build_loadout("swift", runes={"swift": "quickstep_rune"}).weapon.stages) == 2
    assert len(gear.build_loadout("swift").weapon.stages) == 3
    # crescent: final stage swing emits one bolt
    w, p, r = arena_with(weapon="spear", runes={"spear": "crescent_rune"})
    r.x = 800
    for i in range(int(2.0 / DT)):
        w.step(DT, {0: Command(aim=(500, 300), attack=(i % 10 == 0))})
    assert sum(1 for b in w.bolts if b.spell is gear.CRESCENT) <= 1
    w, p, r = arena_with(weapon="heavy", runes={"heavy": "aftershock_rune"})
    r.x = 800
    seen = False
    for i in range(int(2.5 / DT)):
        w.step(DT, {0: Command(aim=(500, 300), attack=(i % 10 == 0))})
        seen |= any(g.spell is gear.AFTERSHOCK for g in w.glyphs)
    assert seen


def test_mirror_rune_and_aegis_ward_on_parry():
    for rock, rune in (("kite", {"kite": "mirror_rune"}), ("bastion_shield", {})):
        w, p, r = arena_with(rock=rock, runes=rune)
        r.x, r.y = 330, 300
        p.facing = 0.0
        # rival swings; player raises guard right before contact (parry window)
        for i in range(int(1.0 / DT)):
            a = r.action
            g = a is not None and a.kind == "weapon" and a.phase == "windup" and \
                a.t > a.stage.windup - 0.1
            w.step(DT, {0: Command(aim=(330, 300), guard=g), 1: Command(aim=(300, 300),
                                                                         attack=(i == 0))})
            evs = w.drain_events()
            if any(e.kind == "parry" for e in evs):
                break
        else:
            pytest.fail("no parry")
        if rock == "kite":
            assert any(b.spell is gear.MIRROR_PULSE for b in w.bolts)
        else:
            assert p.ward > 0


def test_ward_absorbs_once_and_never_stacks():
    w, p, r = arena_with()
    w.grant_ward(p)
    t = p.ward
    w.grant_ward(p, 10)
    assert p.ward == t
    hp = p.hp
    assert w.resolve_hit(r, p, "weapon", 10, 0, r.x, r.y) == "warded"
    assert w.resolve_hit(r, p, "weapon", 10, 0, r.x, r.y) == "hit" and p.hp == hp - 10


def test_effects_cleared_on_encounter_end():
    w, p, r = arena_with(spells=("echo_tome", "glyph"), rock="wall")
    run(w, Command(aim=(500, 300), spell=(True, False, False)), 60)
    run(w, Command(aim=(500, 300), spell=(False, False, True)), 60)
    w.end_encounter()
    assert not (w.bolts or w.glyphs or w.servants or w.barriers or w.swings or w.seal)
    assert w.fighters == [p]


# ---------------------------------------------------------------- guardians and gods
def boss(eid):
    data = content.enemy(eid)
    prof = data.get("profile", {})
    weapon = data["phases"][0]["weapon"] if "phases" in data else data["weapon"]
    p = make_fighter(0, 0, "P", gear.build_loadout(), 300, 320)
    w = WorldArena((960, 640), [], p)
    b = make_fighter(1, 1, data["name"], gear.build_loadout(weapon), 600, 320,
                     hp=data["hp"], collider=prof.get("collider_radius", 8),
                     hurt=prof.get("hurt_radius", 7))
    w.begin_encounter(b, (160, 180, 650, 280))
    ctrl = RivalController(1, 1, prof.get("ai", "duelist"))
    w.director = BossDirector(w, b, eid, data, ctrl)
    return w, p, b, ctrl


def test_guardian_profiles_distinct():
    w, p, b, _ = boss("bastion")
    assert b.collider == 22 and b.hurt == 24 and b.max_hp == 145
    b.hp = 70
    evs = run(w, steps=int(8 / DT))
    assert sum(e.kind == "phase" for e in evs) == 1
    assert sum(e.kind == "floor_pulse" for e in evs) >= 1
    assert sum(1 for g in w.glyphs if g.spell is gear.FLOOR_PULSE and not g.fired) <= 1
    w, p, b, _ = boss("archivist_boss")
    peak = 0
    b.hp = 50
    for _ in range(int(15 / DT)):
        w.step(DT, {})
        w.drain_events()
        peak = max(peak, len([s for s in w.servants if s.owner is b]))
    assert 1 <= peak <= 3
    w, p, b, _ = boss("severed_champion")
    assert not w.director._echo_cap() and not w.director._pulse_on()
    b.hp = 60
    run(w, steps=2)
    assert b.loadout.weapon is gear.ILYAN_SEVERED and not w.servants


@pytest.mark.parametrize("god", game.GODS)
def test_god_phases_once_in_order(god):
    w, p, b, ctrl = boss(god)
    phases = content.enemy(god)["phases"]
    b.hp = b.max_hp * 0.2                              # crosses both thresholds at once
    evs = run(w, steps=3)
    idx = [e["index"] for e in evs if e.kind == "phase"]
    assert idx == [2, 3] and b.hp == pytest.approx(b.max_hp * 0.2)
    assert ctrl.personality == phases[2]["personality"]
    assert b.loadout.weapon_id == phases[2]["weapon"]
    assert not [e for e in run(w, steps=60) if e.kind == "phase"]


# ---------------------------------------------------------------- transactions & saves
def test_transactions():
    s = GameState.new("veyra", seed=1)
    assert s.buy_item("spear") == (False, content.story()["npc_dialogue"]["merchant"]
                                   ["insufficient"][0])
    s.gold = 300
    assert s.buy_item("spear")[0] and not s.buy_item("spear")[0]
    assert s.equip_item("spear")[0] and s.equipped["weapon"] == "spear"
    assert s.install_rune("spear", "crescent_rune")[0]
    assert not s.install_rune("spear", "crescent_rune")[0]
    assert not s.install_rune("spear", "mirror_rune")[0]          # ineligible
    assert s.install_rune("spear", "quickstep_rune")[0] and s.runes["spear"] == "quickstep_rune"
    assert not s.learn_spell("starfall")[0]                       # act-locked
    assert s.learn_spell("frost_ring")[0] and not s.learn_spell("frost_ring")[0]
    assert not s.equip_spell("q", "glyph")[0]                     # duplicate across Q/E
    assert s.equip_spell("q", "frost_ring")[0]
    assert not s.claim_relic("bastion_shield")[0]                 # blessed cannot claim
    s.hp = 10
    assert s.buy_tonic()[0] and s.buy_tonic()[0] and not s.buy_tonic()[0]
    assert s.rest()[0] and not s.rest()[0]
    s.guardians = 1
    assert s.learn_spell("starfall")[0]


def test_save_roundtrip_corrupt_and_no_replay(save_dir):
    c = Campaign(GameState.new("unblessed", seed=4), saver=game.write_save)
    drain(c)
    walk_exit(c)
    drain(c)
    t = c.map["treasures"][0]
    c.player.x, c.player.y = t["position"]
    c.update(DT, Command())
    drain(c)
    gold = c.state.gold
    st, status = game.read_save()
    assert status == "ok" and st.gold == gold and t["id"] in st.claimed
    c2 = Campaign(st)
    c2.player.x, c2.player.y = t["position"]
    c2.update(DT, Command())
    assert c2.state.gold == gold                                  # no replayed reward
    assert not list(save_dir.glob("*.tmp"))
    game.save_path().write_text("{broken", encoding="utf-8")
    assert game.read_save() == (None, "corrupt")
    assert game.backup_corrupt_save().exists() and game.read_save()[1] == "missing"
    bad = st.to_dict()
    bad["owned"].append("laser")
    game.save_path().write_text(json.dumps(bad), encoding="utf-8")
    assert game.read_save()[1] == "corrupt"


def test_tutorial_safe_and_completes():
    c = Campaign(GameState.new("syth", seed=1))
    drain(c)
    c.start_tutorial()
    gold, hp = c.state.gold, c.player.hp
    seq = [Command(move=(1, 0))] * 80 + [Command(attack=True)] + [Command()] * 60 + \
          [Command(guard=True)] * 5 + [Command()] * 30 + [Command(dash=True, move=(0, 1))] + \
          [Command()] * 60 + [Command(spell=(True, False), aim=(600, 320))] + [Command()] * 60
    for cmd in seq:
        c.update(DT, cmd)
    assert c.tutorial_step["id"] == "interact"
    c.tutorial_ack()
    c.tutorial_ack()
    assert c.tutorial is None and c.state.tutorial_done
    assert c.state.gold == gold and c.player.hp == hp


def test_huts_present_every_guardian_and_divine_map():
    for m in content.floors():
        if m["kind"] in ("guardian", "divine"):
            assert {h["type"] for h in m["huts"]} == {"store", "workshop", "library"}


# ---------------------------------------------------------------- app (headless)
def test_app_home_hut_freeze_and_camera(monkeypatch):
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    pg = pytest.importorskip("pygame")
    from prototype_v3.campaign_app import CampaignApp
    app = CampaignApp(seed=1)

    def key(k):
        return pg.event.Event(pg.KEYDOWN, key=k, mod=0, unicode="")
    app.frame(1 / 60, [])
    assert app.scene == "home" and not app.continue_ok
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.scene == "covenant"
    app.frame(1 / 60, [key(pg.K_RETURN)])
    c = app.camp
    while c.busy:
        app.frame(1 / 60, [key(pg.K_RETURN)])
    app.frame(1 / 60, [])
    # camera: screen centre maps to the world point under it
    c.player.x, c.player.y = 800, 500
    app.frame(1 / 60, [])
    cx, cy = app.cam
    d = app.disp
    d.shake = (-cx, -cy)
    wx, wy = d.screen_to_world(*d.world_to_screen(700, 450))
    assert (round(wx), round(wy)) == (700, 450) and cx > 0 and cy > 0
    d.shake = (0.0, 0.0)
    # hut overlay freezes the world and returns to the exact position
    hut = content.campaign()["hub"]["huts"][0]
    c.player.x, c.player.y = hut["position"][0], hut["position"][1] + 10
    app.frame(1 / 60, [key(pg.K_f)])
    assert app.overlay == "menu"
    t, pos = c.world.time, (c.player.x, c.player.y)
    for _ in range(30):
        app.frame(1 / 60, [])
    assert c.world.time == t
    app.frame(1 / 60, [key(pg.K_ESCAPE)])
    assert app.overlay is None and (c.player.x, c.player.y) == pos
    assert not any(app.pending.values())
