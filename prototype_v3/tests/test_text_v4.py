"""PKG-004 text integration checks (copy, numbers, story coverage, text fit).

Campaign coverage uses the same test-only traversal as test_release_v1 (real
map entry, zone trigger, encounter start and end; foes' HP set to 0 to win).
The text-fit checks draw every scene headless and measure each string with
the game's own font metrics, at the default 640x360 window and at resized
windows. They are measurements, not screenshots.
"""
from __future__ import annotations

import json
import os
import re
import string
from pathlib import Path

import pytest

from prototype_v3 import config as C
from prototype_v3 import content, game, gear
from prototype_v3 import player_text as PT
from prototype_v3.campaign import Campaign
from prototype_v3.game import GameState
from prototype_v3.sim import Command

DT = C.SIM_DT
PKG = Path(__file__).resolve().parents[1]
ROOT = PKG.parent
PACKAGE = ROOT / "packages" / "PKG-004-text-revision"
DEV_KEYS = {"implementation_note", "trigger_note", "details_policy", "status", "schema",
            "unimplemented_hidden", "credits_policy", "unchanged", "remove_developer_note"}


@pytest.fixture(autouse=True)
def save_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWN_SAVE_DIR", str(tmp_path))
    return tmp_path


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)


# =================================================================== copy fidelity
def test_story_is_the_final_copy_with_one_documented_departure():
    final = json.loads((PACKAGE / "story.final.json").read_text(encoding="utf-8"))
    live = content.story()
    assert live["credits"][-1] == "Asset credits and licenses: prototype_v3/LICENSES.md and ART_V1.md"
    assert final["credits"][-1] == "Asset credits and licenses: LICENSES.md and ART_V1.md"
    live = json.loads(json.dumps(live))
    live["credits"][-1] = final["credits"][-1]
    assert live == final                      # every other value, id and position is verbatim


def test_ui_and_item_copy_is_verbatim_without_developer_notes():
    items = json.loads((PACKAGE / "items.final.json").read_text(encoding="utf-8"))
    ui = json.loads((PACKAGE / "ui.final.json").read_text(encoding="utf-8"))
    d = PT.data()

    def strip(x):
        if isinstance(x, dict):
            return {k: strip(v) for k, v in x.items() if k not in DEV_KEYS}
        return [strip(v) for v in x] if isinstance(x, list) else x
    for sec in ("items", "variants", "runes"):
        assert d[sec] == strip(items[sec])
    for sec, val in ui.items():
        if sec not in DEV_KEYS and sec != "schema":
            assert d[sec] == strip(val), sec

    def keys(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from keys(v)
        elif isinstance(x, list):
            for v in x:
                yield from keys(v)
    assert not DEV_KEYS & set(keys(d))
    assert not any("not implemented" in s for s in strings(d))


def test_every_implemented_item_rune_and_variant_has_copy():
    d = PT.data()
    ids = set(gear.WEAPONS) | set(gear.GUARD_ITEMS) | set(gear.ROCK_ACTIONS) | set(gear.SPELLS)
    assert ids | {"tonic", "rest"} == set(d["items"])
    assert set(gear.RELIC_IDS) <= set(d["items"])
    assert set(gear.IMPLEMENTED_RUNES) == set(d["runes"])
    want = {f"{i}:quickstep_rune" for i in gear.QUICK} | {"sling:orbit_rune"}
    assert set(d["variants"]) == want
    # hidden: unimplemented runes and spells are neither in the copy nor offered
    hidden = {r for r in gear.RUNES if r not in gear.IMPLEMENTED_RUNES}
    hidden |= {s["id"] for s in content.equipment()["spells"] if s["id"] not in gear.SPELLS}
    assert hidden and not hidden & (set(d["items"]) | set(d["runes"]))
    s = GameState.new("unblessed", seed=1)
    s.guardians, s.gold = 3, 9999
    s.owned = ["swift", "heavy", "spear", "kite", "wall", "sling"]
    offered = {r["id"] for i in s.owned for r in s.rune_options(i)}
    offered |= {x["id"] for x in s.library_stock()}
    assert not hidden & offered


def test_numbers_in_the_copy_equal_the_runtime():
    d = PT.data()
    checked = 0
    for sec in ("items", "variants", "runes"):
        for key, entry in d[sec].items():
            got = PT.runtime_stats(key)
            if got is not None:
                assert got == entry["stats"], key
                checked += 1
    assert checked >= 24
    # numbers inside the prose
    shop = content.campaign()["shop"]
    assert f"{shop['heal_amount']} HP over {PT.num(__import__('prototype_v3.campaign', fromlist=['x']).TONIC_HEAL_S)} seconds" \
        in d["items"]["tonic"]["description"]
    assert f"up to {shop['rest_amount']} HP" in d["items"]["rest"]["description"]
    assert f"{round(gear.SLING.chip * 100)}% through" in d["items"]["sling"]["description"]
    assert f"{round(gear.TWIN_WISP.chip * 100)}% through" in d["items"]["twin_wisp"]["description"]
    armor = {s.armor for s in gear.HAMMER.stages}
    assert armor == {15} and "below 15 damage" in d["items"]["heavy"]["description"]
    from prototype_v3.world import MAX_ANCHORS
    assert MAX_ANCHORS == 2 and "6 seconds" in d["covenants"]["veyra"]["locked"]
    assert f"{gear.RESOLVE_PULSE.damage:g} damage" in d["covenants"]["kharos"]["rank1"]
    assert f"{gear.FLOW_ECHO.damage:g} damage" in d["covenants"]["syth"]["rank2"]
    assert f"{gear.SCRIPT_ECHO.damage:g} damage" in d["covenants"]["veyra"]["rank2"]
    assert f"{gear.ANCHOR_BOLT.damage:g} damage" in d["covenants"]["veyra"]["locked"]
    assert game.MAX_TONICS_PER_MAP == 2           # "both available tonics", "Two purchases"
    for rid, r in d["runes"].items():
        assert r["price"] == gear.RUNES[rid]["cost"], rid


def test_descriptions_have_no_engine_jargon_or_raw_fields():
    bad = re.compile(r"\bpx\b|payload|hitbox(?!es \(F3\))|\bstage\b|spell index|_id\b|"
                     r"\bfid\b|enum|\bdeg\b|\{|\}|TODO|implementation", re.I)
    d = PT.data()
    for sec in ("items", "variants", "runes"):
        for key, e in d[sec].items():
            for k in ("description", "stats"):
                assert not bad.search(e[k]), (key, e[k])
    for iid in list(d["items"]):
        it = PT.item_text(iid)
        assert it["description"] and "Relic sword:" not in it["description"]


def test_display_categories():
    assert PT.category("kite") == "Shield"
    assert PT.category("wall") == PT.category("sling") == "Rock tool"
    assert PT.category("bastion_shield") == "Relic shield"
    assert PT.category("champion_blade") == "Relic weapon"
    assert PT.category("echo_tome") == "Relic spell"
    assert {PT.category(s) for s in ("bolt", "glyph", "frost_ring", "starfall",
                                     "twin_wisp")} == {"Spell"}
    assert gear.item_slot("wall") == "rock"                 # runtime slot unchanged


def test_installed_rune_resolves_variant_or_rune_line():
    q = PT.item_text("swift", "quickstep_rune")
    assert q["stats"] == "2-hit combo · 7 / 12 damage" and q["rune"] == "Rune: Quickstep Rune."
    o = PT.item_text("sling", "orbit_rune")
    assert "per stone" in o["stats"] and o["rune"] == "Rune: Orbit Rune."
    c = PT.item_text("heavy", "crescent_rune")
    assert c["stats"].startswith("2-hit combo · 22 / 28")
    assert c["rune"].startswith("Rune: Crescent Rune. The final attack") and "(7 bonus" in c["rune"]
    assert PT.item_text("swift")["rune"] == ""


def test_placeholders_all_have_values_in_use():
    fmt = string.Formatter()
    used = {}
    for s in strings(PT.data()):
        for _, field, _, _ in fmt.parse(s):
            if field is not None:
                used.setdefault(field, s)
    assert set(used) <= {"count", "capacity", "path", "state", "god", "gold", "name", "price",
                         "purchased", "limit", "carried", "item", "spell", "rune", "amount",
                         "healed", "slot", "relic", "remaining", "total", "pending", "seconds",
                         "key", "rank", "damage", "guard_damage", "title", "damage_list",
                         "input"}, used
    for s in strings(content.story()):
        assert "{" not in s and "}" not in s


# =================================================================== transactions
def test_transaction_messages_use_final_copy():
    s = GameState.new("unblessed", seed=1)
    s.gold = 0
    assert s.buy_item("heavy") == (False, "Not enough gold.")
    s.gold = 500
    assert s.buy_item("heavy") == (True, "Purchased Granite Hammer.")
    assert s.buy_item("heavy") == (False, "You already own this item.")
    assert s.buy_item("nope") == (False, "This item is not available here yet.")
    assert s.buy_tonic() == (True, "Purchased a healing tonic. 1 carried.")
    s.buy_tonic()
    assert s.buy_tonic() == (False, "You have bought both available tonics in this area.")
    assert s.equip_item("heavy") == (True, "Equipped Granite Hammer.")
    assert s.equip_item("spear") == (False, "You don't own this item.")
    s.owned.append("bolt")
    assert s.equip_item("bolt") == (False, "This item cannot be equipped in that slot.")
    assert s.install_rune("heavy", "crescent_rune") == \
        (True, "Inscribed Crescent Rune on Granite Hammer.")
    assert s.install_rune("heavy", "crescent_rune") == (False, "This rune is already installed.")
    assert s.install_rune("heavy", "orbit_rune")[1] == "This rune cannot be applied to that equipment."
    assert s.equip_spell("q", "starfall") == (False, "Learn this spell before equipping it.")
    q, e = s.equipped["q"], s.equipped["e"]
    assert s.equip_spell("e", q) == \
        (False, "This spell is already equipped to Q. Choose a different spell.")
    assert s.equip_spell("q", e)[1] == "This spell is already equipped to E. Choose a different spell."
    assert s.learn_spell(q) == (False, "You already know this spell.")
    blessed = GameState.new("kharos", seed=1)
    assert blessed.claim_relic("bastion_shield") == (False, "Only the Unblessed may claim this relic.")
    assert s.claim_relic("bastion_shield") == (True, "Claimed Bastion's Aegis.")
    assert s.claim_relic("echo_tome") == (True, "Learned Echo Necromancy.")
    assert s.claim_relic("echo_tome") == (False, "This relic is no longer available.")


def test_tonic_rest_and_recovery_report_actual_hp():
    c = Campaign(GameState.new("kharos", seed=3))
    c.script.clear()
    s = c.state
    s.carried_tonics, s.gold = 2, 200
    c.player.hp = s.max_hp - 10
    ok, msg = c.use_tonic()
    assert ok and msg == "Healing started: up to 10 HP. 1 tonics left."   # capped nominal
    assert c.regen == content.campaign()["shop"]["heal_amount"]            # mechanics unchanged
    c.player.hp = s.max_hp
    assert c.use_tonic() == (False, "Your health is already full.")
    c.player.hp = s.max_hp - 7
    assert c.rest() == (True, "Rested. Recovered 7 HP.")
    assert c.rest() == (False, "You have already rested in this area.")
    c.regen = 5.0
    c.interrupt_regen()
    assert c.toasts[-1][0] == "Healing interrupted — remaining healing lost."
    # exploration exit: actual recovered HP, not the nominal amount
    c.enter_map(0)
    c.script.clear()
    c.player.hp = s.max_hp - 3
    c.leave_map()
    assert any(t[0] == "Area cleared. Recovered 3 HP." for t in c.toasts)


# =================================================================== story coverage
def drain(c: Campaign, log: list, pick: int = 0) -> None:
    for _ in range(400):
        if not c.script:
            return
        e = c.script[0]
        if e[0] == "say":
            log.extend(("say", sp, tx) for sp, tx in e[1])
            c.script.pop(0)
        elif e[0] == "choice":
            log.append(("choice", e[1], tuple(o[0] for o in e[2])))
            c.script.pop(0)
            e[2][min(pick, len(e[2]) - 1)][1]()
        else:
            c.update(DT, Command())


def play(route: str, pick: int = 0):
    log: list = []
    c = Campaign(GameState.new(route, seed=5))
    toasts = []
    orig = c.toast
    c.toast = lambda text, t=2.5: (toasts.append(text), orig(text, t))
    drain(c, log, pick)
    while c.mode != "victory":
        for enc in c.map.get("encounters", []):
            if enc["id"] in c.state.cleared or not enc.get("required"):
                continue
            x, y, w, h = enc["zone"]
            c.player.x, c.player.y = x + w / 2, y + h / 2
            c.player.hp = c.player.max_hp
            c.update(DT, Command())
            drain(c, log, pick)
            for _ in range(12):
                if c.mode != "encounter":
                    break
                for r in c.world.enemies:
                    r.hp, r.ko = 0.0, True              # TEST-ONLY win injection
                c.update(DT, Command())
                drain(c, log, pick)
            if c.mode == "victory":
                break
        if c.mode == "victory":
            break
        ex, ey = c.map["exit"]
        before = c.state.floor
        c.player.x, c.player.y = ex - 30, ey
        for _ in range(200):
            c.update(DT, Command(move=(1.0, 0.0)))
            drain(c, log, pick)
            if c.state.floor != before:
                break
    return c, log, toasts


def said(log):
    return [x[2] for x in log if x[0] == "say"]


MANDATORY = {
    "bastion": "Beneath its divine crest are seven names",
    "scribe_clause": "The first oath has a release clause.",
    "scribe_drain": "The lock draws more each year.",
    "ilyan": "Don't take my post. Break the seal instead.",
    "ilyan_cost": "The trial makes its victors into keepers.",
}


@pytest.mark.parametrize("route", ["kharos", "veyra", "syth"])
def test_blessed_route_story_ranks_and_ending(route):
    c, log, toasts = play(route)
    pages = said(log)
    text = "\n".join(pages)
    story = content.story()
    for key, line in MANDATORY.items():
        assert line in text, key
    god = c.state.final_god
    fin = story["divine_finales"][god]
    for ln in fin["boss"] + fin["clear"]:
        assert ln.split(": ", 1)[-1] in text
    for ln in story["routes"][route]["ending"]:
        assert ln in text
    assert story["npc_dialogue"]["archivist"]["after_victory"][0] in text
    cov = PT.data()["covenants"][route]
    assert cov["rank1"] in pages and cov["rank2"] in pages       # mechanical unlock pages
    assert "Rank 1" in toasts and "Rank 2" in toasts
    assert f"Final challenge: {content.enemy(god)['name']}" in toasts
    assert not [x for x in log if x[0] == "choice" and x[1].startswith("Claim")]
    assert story["routes"][route]["doubt"].split(": ", 1)[-1] in text
    assert any(t.startswith("Guardian defeated. Recovered") for t in toasts)
    assert any(t.startswith("Encounter cleared: +") for t in toasts)
    for t in toasts:
        assert "{" not in t


@pytest.mark.parametrize("pick", [0, 1, 2])
def test_unblessed_relic_claim_decline_and_god_choice(pick):
    c, log, toasts = play("unblessed", pick=pick)
    text = "\n".join(said(log))
    story = content.story()
    god = game.GODS[pick]
    assert c.state.final_god == god
    choices = [x for x in log if x[0] == "choice"]
    god_choice = [x for x in choices if x[1] == "Choose the god you will challenge"]
    assert god_choice and len(god_choice[0][2]) == 3
    relic = [x for x in choices if x[1].startswith("Claim ")]
    assert [x[1] for x in relic] == [f"Claim {gear.item_name(r)}?" for r in gear.RELIC_IDS]
    assert all(x[2] == ("Claim", "Leave behind") for x in relic)
    assert said(log).count(PT.t("objective.relic_warning")) == 3
    for r in gear.RELIC_IDS:
        for ln in story["relic_dialogue"][r]:
            assert ln.split(": ", 1)[-1] in text
    if pick == 0:
        assert "Claimed Bastion's Aegis." in toasts and "Learned Echo Necromancy." in toasts
        assert c.state.equipped["rock"] != "bastion_shield"          # claim does not equip
    else:
        assert toasts.count("Relic left behind.") == 3
    for key, line in MANDATORY.items():
        assert line in text, key
    fin = story["divine_finales"][god]
    for ln in fin["boss"] + fin["clear"]:
        assert ln.split(": ", 1)[-1] in text
    assert story["unblessed_finale_lines"][god].split(": ", 1)[-1] in text
    for ln in story["routes"]["unblessed"]["ending"]:
        assert ln.split(": ", 1)[-1] in text
    assert not any(p in said(log) for p in (PT.data()["covenants"]["unblessed"]["rank1"],))


@pytest.mark.parametrize("god", game.GODS)
def test_divine_phase_lines_follow_the_phase_events(god):
    c = Campaign(GameState.new("unblessed", seed=2))
    c.state.final_god = god
    c.script.clear()
    c.enter_map(len(content.floors()) - 1)
    log: list = []
    drain(c, log)
    enc = next(e for e in c.map["encounters"] if e.get("final"))
    x, y, w, h = enc["zone"]
    c.player.x, c.player.y = x + w / 2, y + h / 2
    c.update(DT, Command())
    drain(c, log)
    assert c.mode == "encounter"
    boss = c.world.rival
    boss.hp = boss.max_hp * 0.2
    for _ in range(4):
        c.update(DT, Command())
        drain(c, log)
    text = "\n".join(said(log))
    fin = content.story()["divine_finales"][god]
    for ph in ("phase2", "phase3"):
        for ln in fin[ph]:
            assert ln.split(": ", 1)[-1] in text, ph


def test_guardian_phase_titles_are_display_aliases():
    assert PT.phase_title("bastion", "Phase two") == "Last Order"
    assert PT.phase_title("archivist_boss", "Phase two") == "Deleted Witnesses"
    assert PT.phase_title("severed_champion", "Phase two") == "One Last Dance"
    assert PT.phase_title("god_kharos", "The Weight of an Oath") == "The Weight of an Oath"


# =================================================================== app: screens and fit
pg = pytest.importorskip("pygame")


@pytest.fixture
def app(monkeypatch):
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    from prototype_v3 import music
    monkeypatch.setattr(music, "start", lambda *a, **k: None)
    monkeypatch.setattr(music, "play", lambda *a, **k: None)
    from prototype_v3.campaign_app import CampaignApp
    return CampaignApp(seed=1)


def key(k):
    return pg.event.Event(pg.KEYDOWN, key=k, mod=0, unicode="")


class Recorder:
    """Wraps UI.text / UI.button and records what would be drawn."""

    def __init__(self, ui):
        self.ui, self.texts, self.buttons = ui, [], []
        self._text, self._button = ui.text, ui.button

        def text(txt, x, y, size=8, color=C.TEXT, align="left", shadow=True, valign="top"):
            self.texts.append((str(txt), x, y, size, align))
            return self._text(txt, x, y, size, color, align, shadow, valign)

        def button(x, y, w, h, label, action=None, enabled=True, size=8, accent=C.GOLD,
                   selected=False):
            self.buttons.append((str(label), x, y, w, h, size))
            return self._button(x, y, w, h, label, action, enabled, size, accent, selected)
        ui.text, ui.button = text, button

    def check(self, where):
        ui = self.ui
        for txt, x, y, size, align in self.texts:
            assert "{" not in txt and "}" not in txt, (where, txt)
            w = ui.width(txt, size)
            left = x - w / 2 if align == "center" else x - w if align == "right" else x
            assert left >= -0.5 and left + w <= C.LOGICAL_W + 0.5, (where, txt, left, w)
            assert y + size >= 0 and y <= C.LOGICAL_H, (where, txt)
        for label, x, y, w, h, size in self.buttons:
            assert ui.width(label, size) <= w - 2, (where, label, w)
        self.texts, self.buttons = [], []


def full_state(app, route="unblessed"):
    st = GameState.new(route, seed=4)
    st.gold, st.guardians = 999, 3
    st.owned = ["swift", "heavy", "spear", "kite", "wall", "sling", "bastion_shield",
                "champion_blade"]
    st.learned = list(gear.SPELLS)
    st.runes = {"swift": "quickstep_rune", "sling": "orbit_rune", "heavy": "crescent_rune",
                "kite": "mirror_rune", "wall": "echo_wall", "spear": "aftershock_rune"}
    st.carried_tonics = 2
    camp = Campaign(st, saver=app.saver)
    camp.script.clear()
    app.start_campaign(camp)
    return camp


SIZES = [(640, 360), (1280, 720), (1366, 768), (1920, 1080), (800, 600), (1024, 576)]


@pytest.mark.parametrize("size", SIZES)
def test_every_screen_fits(app, size):
    app.disp.resize(*size)
    app.screen = pg.display.set_mode(size)
    rec = Recorder(app.ui)

    def draw(where):
        app.draw()
        rec.check(where)
    for status in ("missing", "ok", "corrupt"):
        app.scene, app.save_status, app.message = "home", status, ""
        app.settings["completions"] = [{"route": "kharos", "god": "god_kharos", "seed": 1}]
        draw(f"home {status}")
    app.message = PT.t("home.corrupt_success", path=str(game.save_path()) + ".corrupt")
    draw("home backed up")
    app.message = ""
    app.scene = "confirm_new"
    draw("confirm_new")
    app.scene = "covenant"
    for i, r in enumerate(("kharos", "veyra", "syth", "unblessed")):
        app.sel = i
        draw(f"covenant {r}")
        rows = app.covenant_card(r)
        assert rows[-1][1] + rows[-1][2] * 1.25 <= 290, r          # inside the 250-tall card
    app.scene = "settings"
    for i in range(6):
        app.sel = i
        draw(f"settings {i}")
    app.scene = "credits"
    draw("credits")
    # play: HUD for every route and rank
    for route in ("kharos", "veyra", "syth", "unblessed"):
        camp = full_state(app, route)
        for rank in (0, 1, 2):
            camp.state.rank = rank
            camp.player.ward = 1.5
            camp.regen = 12
            draw(f"hud {route} {rank}")
    camp = full_state(app, "unblessed")
    # menus
    for kind in ("store", "workshop", "library", "inventory"):
        hut = {"type": kind, "title": {"store": "Mara's Lantern Store",
                                       "workshop": "Orin's Rune Workshop",
                                       "library": "Neri's Wandering Library"}.get(kind, ""),
               "art": ""} if kind != "inventory" else None
        app.open_menu(kind, hut)
        entries = app.menu_entries()
        assert entries, kind
        for i, e in enumerate(entries):
            app.menu["sel"] = i
            app.menu["msg"] = PT.t("transactions.duplicate_spell", slot="Q")
            app.draw()
            detail = [t for t in rec.texts if t[1] == 340 and 72 <= t[2] < 300]
            assert detail and max(y + s * 1.25 for _, _, y, s, _ in detail) <= 280, \
                (kind, e["label"])
            assert app.ui.width(e["label"], 6) + app.ui.width(e["right"], 6) + 4 <= 261, \
                (kind, e["label"], e["right"])
            rec.check(f"{kind} {e['label']}")
            for label, fn, conf in e["actions"]:
                if conf:
                    app.menu["confirm"] = (conf, fn)
                    draw(f"{kind} confirm {label}")
                    app.menu["confirm"] = None
        app.close_menu()
    # pause in both modes
    app.overlay = "pause"
    draw("pause explore")
    app.overlay = None
    # dialogue: the longest page of every list, and choices
    longest = []
    story = content.story()
    for ln in strings(story):
        if len(ln) > 120:
            longest.append(ln)
    for ln in sorted(longest, key=len)[-12:]:
        camp.script = [("say", content.pages([ln]))]
        app.dlg_idx = 0
        app._dlg_t = 1e6
        draw("dialogue")
        lines = app.ui.wrap(content.pages([ln])[0][1], 556, 7.5)
        assert 266 + len(lines) * 7.5 * 1.25 <= 336, ln
    for title, opts in ((PT.t("dialogue.tutorial_offer"),
                         [PT.t("dialogue.tutorial_begin"), PT.t("dialogue.tutorial_skip")]),
                        (PT.t("objective.god_choice"), ["Kharos, Hand of Stone",
                                                        "Veyra, Hand of Script",
                                                        "Syth, Hand of the Blade"]),
                        (PT.t("objective.relic_choice", name="Bastion's Aegis"),
                         [PT.t("objective.claim"), PT.t("objective.decline")]),
                        ("The Archivist", [PT.t("dialogue.archivist_talk"),
                                           PT.t("dialogue.archivist_training"),
                                           PT.t("dialogue.archivist_leave")])):
        camp.script = [("choice", title, [(o, lambda: None) for o in opts])]
        draw(f"choice {title}")
        assert app.ui.width(title, 7.5) <= 300
    camp.script = []
    # tutorial panel, every step
    camp.state.floor = -1
    for i, step in enumerate(story["tutorial"]["steps"]):
        camp.tutorial = i
        draw(f"tutorial {step['id']}")
        assert len(app.ui.wrap(step["text"], 384, 5)) * 6.25 + 301 <= 327, step["id"]
    camp.tutorial = None
    # toasts: every toast template with long names
    for txt in (PT.t("objective.exit_locked", name="Refuge Keeper's Guard"),
                PT.t("objective.group_toast", name="Refuge Keeper's Guard", total=6),
                PT.t("objective.god_selected", god="Syth, Hand of the Blade"),
                PT.t("transactions.tonic_interrupted"),
                PT.t("objective.guardian_recovery", healed=35),
                PT.t("objective.boss", name="Bastion, Keeper of Stone"), "Rank 2"):
        assert app.ui.width(txt, 9) + 22 <= C.LOGICAL_W, txt
    # defeat / victory
    camp.state.final_god = "god_syth"
    app.scene = "defeat"
    camp.mode = "defeat"
    draw("defeat")
    app.scene = "victory"
    camp.mode = "victory"
    draw("victory")


def _start(app, enc_id, route="veyra"):
    st = GameState.new(route, seed=7)
    c = Campaign(st, saver=app.saver)
    c.script.clear()
    for fl, m in enumerate(content.floors()):
        for e in m.get("encounters", []):
            if e["id"] == enc_id:
                c.enter_map(fl)
                c.script.clear()
                x, y, w, h = e["zone"]
                c.player.x, c.player.y = x + w / 2, y + h / 2
                c.update(DT, Command())
                c.script.clear()
                app.start_campaign(c)
                return c
    raise KeyError(enc_id)


@pytest.mark.parametrize("enc_id", ["archive_pages", "refuge_optional", "vault_bastion",
                                    "archive_keeper", "court_champion"])
def test_encounter_hud_and_pause_fit(app, enc_id):
    try:
        c = _start(app, enc_id)
    except KeyError:
        pytest.skip(f"no encounter {enc_id}")
    assert c.mode == "encounter"
    rec = Recorder(app.ui)
    app.draw()
    rec.check(f"encounter {enc_id}")
    obj = app.objective()
    assert obj.startswith("Defeat ")
    if c.world.director is not None and c.enemy_id in PT.data()["guardian_phase_titles"]:
        from prototype_v3.sim import Command as Cmd
        boss = c.world.rival
        boss.hp = boss.max_hp * 0.3
        c.update(DT, Cmd())
        evs = c.frame_events
        assert [e for e in evs if e.kind == "phase"]
        app.renderer.feed(evs)
        app.draw()
        alias = PT.data()["guardian_phase_titles"][c.enemy_id]
        shown = [t[0] for t in rec.texts]
        assert f"{boss.name} — {alias}" in shown
        assert any(t.text == alias.upper() for t in app.renderer.texts)
        rec.check(f"phase two {enc_id}")
        c.script.clear()
    app.overlay = "pause"
    app.draw()
    rec.check("pause encounter")
    labels = app.pause_items()
    assert labels[4] == "Return to title"


def test_pause_actions_keep_their_identity(app):
    camp = full_state(app, "kharos")
    app.overlay, app.sel = "pause", 0
    ids = [i for i, _ in app.pause_entries()]
    assert ids == ["resume", "inventory", "settings", "hitstop", "home", "quit"]
    assert app.pause_items()[3] in ("Impact pause: On", "Impact pause: Off")
    assert app.pause_items()[4] == "Save & return to title"
    before = app.settings.get("hitstop", True)
    app.sel = 3
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.settings.get("hitstop") is (not before)
    # save & return, then Continue restores the run
    camp.player.x += 5
    app.sel = 4
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.scene == "home" and app.camp is None and app.continue_ok
    app.sel = 1
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.scene == "play" and app.camp.state.route == "kharos"


def test_new_game_flow_and_save_failure_message(app, monkeypatch):
    app.frame(1 / 60, [])
    app.frame(1 / 60, [key(pg.K_RETURN)])              # New game -> covenant
    assert app.scene == "covenant"
    app.frame(1 / 60, [key(pg.K_RETURN)])              # Kharos
    c = app.camp
    pages = [p for e in c.script if e[0] == "say" for p in e[1]]
    story = content.story()
    assert pages[0][1] == story["intro"][0]
    assert ("Kharos", story["routes"]["kharos"]["choose"]) in pages
    titles = [e[1] for e in c.script if e[0] == "choice"]
    assert PT.t("dialogue.tutorial_offer") in titles

    def boom(state):
        raise OSError("disk full at /secret/path")
    monkeypatch.setattr(game, "write_save", boom)
    app.saver(c.state)
    assert c.toasts[-1][0] == "Save failed. Your progress may not have been saved."
    assert "secret" not in c.toasts[-1][0]


def test_defeat_and_victory_buttons(app):
    camp = full_state(app, "syth")
    camp.mode = "defeat"
    app.frame(1 / 60, [])
    assert app.scene == "defeat"
    rec = Recorder(app.ui)
    app.draw()
    labels = [b[0] for b in rec.buttons]
    assert labels == ["Retry from checkpoint", "Return to title"]
    app.frame(1 / 60, [key(pg.K_RETURN)])               # retry from checkpoint
    assert app.scene == "play" and app.camp is not camp
    camp = app.camp
    camp.state.final_god = "god_syth"
    camp.mode = "victory"
    app.frame(1 / 60, [])
    assert app.scene == "victory"
    rec = Recorder(app.ui)
    app.draw()
    shown = [t[0] for t in rec.texts]
    assert "THE CROWN IS YOURS" in shown
    assert f"God challenged: Syth, Hand of the Blade · Gold: {camp.state.gold}" in shown
    assert [b[0] for b in rec.buttons] == ["Credits", "Return to title"]
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.scene == "credits"
    app.frame(1 / 60, [key(pg.K_RETURN)])
    assert app.scene == "home"
    assert app.settings["completions"]


def test_credits_use_final_story_lines_and_keep_chris_and_licences(app):
    rows = app.credits_layout()
    shown = [r[0] for r in rows]
    for ln in content.story()["credits"]:
        assert ln in shown
    text = " ".join(shown)
    for name in ("Chris Martinez (Acor1n)", "Marllon Silva (xDeviruchi)", "Glionox",
                 "CraftPix", "prototype_v3/LICENSES.md"):
        assert name in text


@pytest.mark.parametrize("size", [(640, 360), (1280, 720)])
def test_training_screens_fit(monkeypatch, size):
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    from prototype_v3.app import App, PAUSE_ITEMS, weapon_label
    from prototype_v3.equipment import WEAPONS
    lab = App(seed=0)
    lab.disp.resize(*size)
    lab.screen = pg.display.set_mode(size)
    rec = Recorder(lab.ui)
    assert weapon_label(WEAPONS["swift"]) == "Wayfarer's Sword"
    assert WEAPONS["swift"].name == "Swift Blade"                  # runtime name unchanged
    for pi in range(len(lab.personalities)):
        lab.personality_idx = pi
        for wi in (0, 1):
            lab.weapon_idx = lab.rival_weapon_idx = wi
            lab.draw()
            rec.check(f"training setup {pi} {wi}")
    shown = " ".join(t[0] for t in rec.texts) if rec.texts else ""
    lab.frame(1 / 60, [key(pg.K_RETURN)])
    for _ in range(80):
        lab.frame(1 / 60, [])
    rec.texts, rec.buttons = [], []
    lab.draw()
    hud = " ".join(t[0] for t in rec.texts)
    assert "Alternate keys: J attack · Shift/K shield" in hud
    rec.check("training hud")
    lab.paused = True
    lab.draw()
    rec.check("training pause")
    assert len(PAUSE_ITEMS) == 6
    del shown
