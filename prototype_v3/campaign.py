"""Campaign runtime (V1, no pygame): maps, encounters, story triggers and rewards.

The app owns devices and drawing; this module owns rules. It is driven with
`update(dt, command)` at the fixed simulation step and exposes a `script`
queue of dialogue pages and choices. While the script is not empty the world
is frozen (the app shows the shared dialogue overlay / choice menu).

Script entries:
  ("say", [(speaker, text), ...])
  ("choice", title, [(label, callback), ...])
  ("call", callback)                          run as soon as it reaches the front
"""
from __future__ import annotations

import copy
import math

from . import config as C
from . import content, gear
from .game import GameState
from .rival import RivalController
from .sim import Command
from . import groups
from .player_text import encounter_name, t as T
from .world import BossDirector, WorldArena, make_fighter

HUT_RADIUS = content.campaign()["service_huts"]["radius"]
EXIT_RADIUS = 26
NPC_RADIUS = 34
TREASURE_RADIUS = 20
TONIC_HEAL_S = 3.0      # seconds a tonic takes to deliver its healing
HUB = content.campaign()["hub"]
HUB_DATA = dict(HUB, kind="hub", encounters=[], treasures=[], theme="gold", act=0)
WARDEN_POS = (120, 210)


def map_data(floor: int) -> dict:
    return HUB_DATA if floor < 0 else content.floors()[floor]


class Campaign:
    def __init__(self, state: GameState, saver=None):
        self.state = state
        self.saver = saver
        self.script: list = []
        self.toasts: list = []             # [text, seconds_left]
        self.regen = 0.0                   # HP still owed by a heal over time
        self.regen_rate = 0.0              # HP per second while it runs
        self.mode = "explore"              # explore | encounter | defeat | victory
        self.frame_events: list = []
        self.encounter = None              # active encounter dict
        self.controller = None             # legacy/boss controller (fid 1)
        self.controllers: dict = {}        # PKG-002: one controller per live enemy fid
        self.pending: list = []            # PKG-002: (enemy_id, tier) waiting to spawn
        self.group_total = 0
        self.budget = None
        self.enemy_id = ""
        self.tutorial = None               # index into tutorial steps, or None
        self.tut_dist = 0.0
        self.checkpoint = None
        self.steps = 0
        self.enter_map(state.floor, tuple(state.pos) if state.pos else None, initial=True)

    # ------------------------------------------------------------ helpers
    @property
    def busy(self) -> bool:
        return bool(self.script)

    @property
    def map(self) -> dict:
        return map_data(self.state.floor)

    @property
    def player(self):
        return self.world.player

    def say(self, lines, speaker: str = "") -> None:
        pg = content.pages(lines, speaker)
        if pg:
            self.script.append(("say", pg))

    def toast(self, text: str, t: float = 2.5) -> None:
        self.toasts.append([text, t])

    def save(self) -> None:
        """Autosave at a safe point (never during an encounter)."""
        if self.mode != "explore":
            return
        s = self.state
        s.hp = max(1.0, round(self.player.hp, 2))
        s.pos = [round(self.safe_pos[0], 1), round(self.safe_pos[1], 1)]
        self.checkpoint = copy.deepcopy(s.to_dict())
        if self.saver is not None:
            self.saver(s)

    # ---- healing -----------------------------------------------------
    # These live here, not on GameState, because the live fighter owns the real
    # HP: save() copies player.hp -> state.hp, so anything written only to
    # state.hp is overwritten on the very next autosave. Healing must move the
    # player, and let the state follow.
    def use_tonic(self) -> tuple[bool, str]:
        s = self.state
        if s.carried_tonics <= 0:
            return False, T("transactions.no_tonic")
        if self.player.hp >= s.max_hp:
            return False, T("transactions.full_hp")
        amount = float(content.campaign()["shop"]["heal_amount"])
        s.carried_tonics -= 1
        self.regen += amount
        self.regen_rate = amount / TONIC_HEAL_S
        # shown: this tonic's nominal heal, capped by the missing health
        shown = min(amount, s.max_hp - self.player.hp)
        return True, T("transactions.tonic_use", amount=f"{shown:.0f}",
                       carried=s.carried_tonics)

    def rest(self) -> tuple[bool, str]:
        s = self.state
        shop = content.campaign()["shop"]
        if s.map_id in s.rested:
            return False, T("transactions.rest_used")
        if self.player.hp >= s.max_hp:
            return False, T("transactions.full_hp")
        if s.gold < shop["rest_price"]:
            return False, T("transactions.gold")
        s.gold -= shop["rest_price"]
        s.rested.append(s.map_id)
        healed = min(float(shop["rest_amount"]), s.max_hp - self.player.hp)
        self.player.hp += healed
        s.hp = self.player.hp
        return True, T("transactions.rest", healed=f"{healed:.0f}")

    # ---- heal over time ------------------------------------------------
    def _tick_regen(self, dt: float) -> None:
        if self.regen <= 0.0:
            return
        p, s = self.player, self.state
        if p.hp >= s.max_hp:
            self.regen = 0.0
            return
        step = min(self.regen, self.regen_rate * dt, s.max_hp - p.hp)
        p.hp += step
        self.regen -= step
        s.hp = p.hp

    def interrupt_regen(self) -> None:
        if self.regen > 0.0:
            self.regen = 0.0
            self.toast(T("transactions.tonic_interrupted"))

    def refresh_loadout(self) -> None:
        p = self.player
        p.loadout = self.state.loadout()
        p.spell_cd = [0.0, 0.0, 0.0]

    # ------------------------------------------------------------ maps
    def enter_map(self, floor: int, pos=None, initial: bool = False) -> None:
        s = self.state
        s.floor = floor
        m = self.map
        spawn = tuple(pos) if pos else tuple(m["spawn"])
        hp = s.hp
        player = make_fighter(0, 0, "You", s.loadout(), spawn[0], spawn[1], hp=s.max_hp)
        player.hp = hp
        protected = [(m["exit"][0], m["exit"][1], 30), (m["spawn"][0], m["spawn"][1], 24)]
        self.world = WorldArena(m["size"], m.get("obstacles", []), player,
                                seed=s.seed + floor * 31, covenant=(s.route, s.rank),
                                protected=protected)
        self.mode = "explore"
        self.encounter = None
        self.safe_pos = spawn
        self.regen = 0.0          # a heal in progress does not survive a new floor
        story = content.story()
        if floor < 0:
            if s.set_flag("hub_intro"):
                self.say(story["hub"])
                self.say(story["npc_dialogue"]["archivist"]["first"], "The Archivist")
                self.say(story["npc_dialogue"]["merchant"]["first"], "Mara")
        else:
            mid = m["id"]
            sf = story["floors"].get(mid, {})
            if s.set_flag(f"enter:{mid}"):
                self.say(sf.get("enter"))
            if m.get("kind") == "divine" and not s.final_god:
                self.script.append(("call", self._divine_choice))
        self.save()

    def _divine_choice(self) -> None:
        s = self.state
        fin = content.campaign()["finale"]["selection"]
        lines = content.story()["divine_choice"]
        if s.route != "unblessed":
            self.say(lines[s.route])
            self.toast(T("objective.god_auto"))
            self.choose_god(fin[s.route])
            return
        for r in ("kharos", "veyra", "syth"):
            self.say(lines[r])
        self.script.append(("choice", T("objective.god_choice"),
                            [(content.enemy(g)["name"], (lambda g=g: self.choose_god(g)))
                             for g in fin["unblessed"]]))

    def choose_god(self, god: str) -> None:
        s = self.state
        if s.final_god:
            return
        s.final_god = god
        s.set_flag("final_selected")
        self.toast(T("objective.god_selected", god=content.enemy(god)["name"]))
        self.save()

    # ------------------------------------------------------------ update
    def update(self, dt: float, cmd: Command) -> None:
        self.frame_events = []
        for t in self.toasts:
            t[1] -= dt
        self.toasts = [t for t in self.toasts if t[1] > 0]
        while self.script and self.script[0][0] == "call":
            self.script.pop(0)[1]()
        if self.busy or self.mode in ("defeat", "victory"):
            return
        w = self.world
        cmds = {0: cmd}
        if self.mode == "encounter":
            self._enemy_commands(cmds, dt)
        px, py = self.player.x, self.player.y
        hp_before = self.player.hp
        w.step(dt, cmds)
        # Only losing health stops the heal: a parry, dodge or clean block does
        # not, but chip damage through a guard does, because that is real damage.
        if self.player.hp < hp_before - 1e-6:
            self.interrupt_regen()
        else:
            self._tick_regen(dt)
        self.steps += 1
        evs = w.drain_events()
        self.frame_events = evs
        if self.tutorial is not None:
            self._tutorial_events(evs, math.hypot(self.player.x - px, self.player.y - py))
        if self.mode == "encounter":
            if self.budget is not None and w.winner is None:
                self._after_group_step()
            for ev in evs:
                if ev.kind == "phase":
                    self._phase_lines(ev["index"])
            if w.winner is not None:
                self._end_encounter(w.winner)
            return
        self._explore_checks()

    def _explore_checks(self) -> None:
        p, m, s = self.player, self.map, self.state
        for enc in m.get("encounters", []):
            if enc["id"] in s.cleared:
                continue
            x, y, zw, zh = enc["zone"]
            if x <= p.x <= x + zw and y <= p.y <= y + zh:
                if enc.get("final") and not s.final_god:
                    self.script.append(("call", self._divine_choice))
                    p.x, p.y = self.safe_pos
                    return
                self.start_encounter(enc)
                return
        self.safe_pos = (p.x, p.y)
        for t in m.get("treasures", []):
            if t["id"] not in s.claimed and math.hypot(p.x - t["position"][0],
                                                       p.y - t["position"][1]) < TREASURE_RADIUS:
                self.claim_treasure(t)
        ex, ey = m["exit"]
        if math.hypot(p.x - ex, p.y - ey) < EXIT_RADIUS:
            missing = [e for e in m.get("encounters", []) if e.get("required")
                       and e["id"] not in s.cleared]
            if missing:
                msg = T("objective.exit_locked", name=encounter_name(missing[0]))
                if not any(t[0] == msg for t in self.toasts):
                    self.toast(msg)
            elif m.get("kind") != "divine":
                self.leave_map()

    def claim_treasure(self, t: dict) -> None:
        s = self.state
        if not s.claim_gold(t["id"], t["gold"]):
            return
        self.toast(T("objective.treasure", gold=t["gold"]))
        for lore in content.story()["lore_pickups"]:
            if lore["floor"] == self.map["id"] and math.hypot(
                    lore["position"][0] - t["position"][0],
                    lore["position"][1] - t["position"][1]) < 40:
                s.set_flag(f"lore:{lore['id']}")
                self.say([f"{lore['title']}: {lore['text']}"])
        self.save()

    def leave_map(self) -> None:
        s = self.state
        m = self.map
        if m.get("kind") == "exploration" and s.set_flag(f"heal:{m['id']}"):
            heal = content.campaign()["recovery"]["floor_clear_heal"]
            before = self.player.hp
            self.player.hp = min(s.max_hp, self.player.hp + heal)
            self.toast(T("objective.area_recovery", healed=f"{self.player.hp - before:.0f}"))
        s.hp = self.player.hp
        nxt = s.floor + 1
        if nxt >= len(content.floors()):
            return
        s.pos = []
        self.enter_map(nxt)

    # ------------------------------------------------------------ encounters
    def enemy_for(self, enc: dict) -> str:
        if enc.get("final"):
            return self.state.final_god or content.campaign()["finale"]["default_unblessed"]
        return enc["enemy"]

    def start_encounter(self, enc: dict) -> None:
        s, w, p = self.state, self.world, self.player
        p.x, p.y = self.safe_pos
        self.save()                                    # checkpoint just outside the zone
        members = groups.group_for(enc)
        if members:
            self._start_group(enc, members)
            return
        eid = self.enemy_for(enc)
        data = content.enemy(eid)
        prof = data.get("profile", {})
        if "phases" in data:
            weapon, pers = data["phases"][0]["weapon"], data["phases"][0]["personality"]
        else:
            weapon, pers = data["weapon"], prof.get("ai", data.get("personality", "duelist"))
        if eid == "severed_champion":
            weapon = "champion_blade"
        lo = gear.build_loadout(weapon, "kite", ("bolt", "glyph"))
        z = enc["zone"]
        zx, zy, zw, zh = z
        far_right = p.x < zx + zw / 2
        rx = zx + zw - 50 if far_right else zx + 50
        ry = zy + zh / 2
        col = prof.get("collider_radius", 14 if "phases" in data else C.COLLIDER_R)
        hurt = prof.get("hurt_radius", 13 if "phases" in data else C.HURT_R)
        rival = make_fighter(1, 1, data["name"], lo, rx, ry, hp=float(data["hp"]),
                             collider=col, hurt=hurt)
        rival.facing = math.pi if far_right else 0.0
        rival.enemy_id = eid
        w.begin_encounter(rival, z)
        self.controller = RivalController(1, seed=s.seed + len(s.cleared) * 13 + 5,
                                          personality=pers)
        self.controllers = {rival.fid: self.controller}
        self.pending, self.group_total, self.budget = [], 1, None
        if enc.get("boss"):
            w.director = BossDirector(w, rival, eid, data, self.controller)
        self.encounter = enc
        self.enemy_id = eid
        self.mode = "encounter"
        story = content.story()
        mid = self.map["id"]
        if enc.get("final"):
            self.say(story["floors"]["sanctum"].get("boss"))
            self.say(story["divine_finales"][eid]["boss"])
        elif enc.get("boss"):
            self.say(story["floors"].get(mid, {}).get("boss"))
        else:
            line = story["encounter_dialogue"].get(enc["id"])
            if line:
                self.say([line])
            else:
                self.toast(T("objective.boss", name=data["name"]))

    # ------------------------------------------------------------ groups (PKG-002)
    @property
    def enemies_remaining(self) -> int:
        return len(self.world.enemies) + len(self.pending) if self.mode == "encounter" else 0

    @property
    def is_group(self) -> bool:
        return self.mode == "encounter" and self.budget is not None

    def _start_group(self, enc: dict, members) -> None:
        s, w = self.state, self.world
        roster = groups.build_roster(members)
        w.begin_group([], enc["zone"])
        self.controllers = {}
        self.controller = None
        self.pending = list(roster)
        self.group_total = len(roster)
        self.budget = groups.AttackBudget()
        self.spawn_seed = s.seed * 1009 + len(s.cleared) * 97 + 11
        self._spawn_pending(first=True)
        self.encounter = enc
        self.enemy_id = roster[0][0]
        self.mode = "encounter"
        line = content.story()["encounter_dialogue"].get(enc["id"])
        if line:
            self.say([line])
        else:
            self.toast(T("objective.group_toast", name=encounter_name(enc),
                         total=self.group_total))

    def _spawn_pending(self, first: bool = False) -> None:
        """Spawn waiting members while below max_alive and legal space exists. Members
        that do not fit wait (bounded, deterministic); the encounter cannot finish
        while any are pending."""
        w = self.world
        cap = groups.data()["limits"]["max_alive"]
        room = min(cap - len(w.enemies), len(self.pending))
        if room <= 0:
            return
        self.spawn_seed += 1
        pts = groups.spawn_points(w, room, w.bounds, (self.player.x, self.player.y),
                                  self.spawn_seed)
        if not pts and not w.enemies:
            # documented safe fallback: nobody alive and no spot at the normal distance
            # from the player -> accept any legal spot at least 40 px away (no softlock)
            pts = groups.spawn_points(w, room, w.bounds, (self.player.x, self.player.y),
                                      self.spawn_seed, min_player=40.0)
        for (x, y) in pts:
            eid, tier = self.pending.pop(0)
            f = groups.make_enemy(eid, tier, x, y)
            f.facing = math.atan2(self.player.y - y, self.player.x - x)
            w.add_enemy(f)
            from .rival import PERSONALITIES
            ctrl = RivalController(f.fid, seed=self.spawn_seed * 31 + f.fid,
                                   personality=f.personality)
            if tier == "normal":
                ctrl.p = groups.pace(PERSONALITIES[ctrl.personality])
            self.controllers[f.fid] = ctrl
            if not first:
                w.emit("enemy_spawn", fighter=f)
        w.pending_spawns = len(self.pending)

    def _enemy_commands(self, cmds: dict, dt: float) -> None:
        w = self.world
        en = w.enemies
        for f in en:                                   # every view from the pre-step state
            ctrl = self.controllers.get(f.fid)
            if ctrl is not None:
                cmds[f.fid] = ctrl.command(w.view(f.fid), dt)
        if self.budget is not None:
            near = groups.engaged(en, self.player)
            for f in en:
                c = cmds.get(f.fid)
                if c is None:
                    continue
                if f.fid not in near and not groups.committed(f):
                    groups.hold_back(f, self.player, c)
                elif getattr(f, "tier", "") == "normal":
                    c.move = groups.ally_nudge(f, en, c.move)
            self.budget.filter(en, cmds)

    def _after_group_step(self) -> None:
        live = {f.fid for f in self.world.enemies}
        for fid in [k for k in self.controllers if k not in live]:
            del self.controllers[fid]                  # retired with its fighter
        if self.pending:
            self._spawn_pending()

    def _phase_lines(self, index: int) -> None:
        story = content.story()
        if self.encounter.get("final"):
            self.say(story["divine_finales"][self.enemy_id].get(f"phase{index}"))
        elif index == 2:
            self.say(story["floors"].get(self.map["id"], {}).get("phase2"))

    def _end_encounter(self, winner: int) -> None:
        w = self.world
        if winner != 0:                                # loss or draw: never a reward
            self.mode = "defeat"
            self.say(content.story()["defeat"])
            return
        enc = self.encounter
        s = self.state
        hp = self.player.hp
        w.end_encounter()
        self.controllers, self.pending, self.budget = {}, [], None
        self.player.hp = max(1.0, hp)
        self.mode = "explore"
        self.encounter = None
        s.cleared.append(enc["id"])
        story = content.story()
        if enc.get("gold") and s.claim_gold(f"gold:{enc['id']}", enc["gold"]):
            self.toast(T("objective.reward", gold=enc["gold"]))
        if enc.get("final"):
            self._final_victory()
            return
        if enc.get("boss"):
            mid = self.map["id"]
            s.guardians += 1
            if s.set_flag(f"guardian_heal:{mid}"):
                heal = content.campaign()["recovery"]["guardian_clear_heal"]
                before = self.player.hp
                self.player.hp = min(s.max_hp, self.player.hp + heal)
                self.toast(T("objective.guardian_recovery",
                             healed=f"{self.player.hp - before:.0f}"))
            self.say(story["floors"].get(mid, {}).get("clear"))
            rank = enc.get("rank")
            route = story["routes"][s.route]
            if rank and s.set_flag(f"rank{rank}"):
                if s.route != "unblessed":
                    s.rank = max(s.rank, rank)
                    w.covenant = (s.route, s.rank)
                    self.toast(T("hud.rank", rank=s.rank))
                self.say([route[f"rank{rank}"]], route["name"].split(" ")[0])
                if s.route != "unblessed":
                    # the patron's line, then one short page saying what changed
                    self.say([T(f"covenants.{s.route}.rank{rank}")])
            if mid == "ilyan_arena" and s.set_flag("doubt"):
                self.say([route["doubt"]])
            relic = enc.get("relic")
            if relic and s.route == "unblessed" and relic not in s.claimed \
                    and relic not in s.declined:
                self.say(story["relic_dialogue"].get(relic))
                self.say([T("objective.relic_warning")])
                name = gear.item_name(relic)
                self.script.append(("choice", T("objective.relic_choice", name=name), [
                    (T("objective.claim"), lambda r=relic: self._claim(r)),
                    (T("objective.decline"), lambda r=relic: self._decline(r))]))
        self.save()

    def _claim(self, relic: str) -> None:
        ok, msg = self.state.claim_relic(relic)
        self.toast(msg)
        self.save()

    def _decline(self, relic: str) -> None:
        self.state.decline_relic(relic)
        self.toast(T("transactions.relic_declined"))
        self.save()

    def _final_victory(self) -> None:
        s = self.state
        story = content.story()
        god = s.final_god or self.enemy_id
        self.say(story["divine_finales"][god]["clear"])
        self.say(story["floors"]["sanctum"]["clear"])
        if s.route == "unblessed":
            self.say([story["unblessed_finale_lines"][god]])
        self.say(story["routes"][s.route]["ending"])
        self.say(story["npc_dialogue"]["archivist"]["after_victory"], "The Archivist")
        s.completed = True
        s.set_flag("crown")
        s.hp = self.player.hp
        self.script.append(("call", self._to_victory))

    def _to_victory(self) -> None:
        self.mode = "victory"
        if self.saver is not None:
            self.saver(self.state)

    # ------------------------------------------------------------ interaction
    def nearby(self):
        """The interaction target near the player: ('hut', hut) | ('npc', name) | None."""
        if self.mode != "explore" or self.busy:
            return None
        p, m = self.player, self.map
        for hut in m.get("huts", []):
            if math.hypot(p.x - hut["position"][0], p.y - hut["position"][1]) < HUT_RADIUS:
                return ("hut", hut)
        if self.state.floor < 0:
            ax, ay = HUB["archivist"]
            if math.hypot(p.x - ax, p.y - ay) < NPC_RADIUS:
                return ("npc", "archivist")
        if m.get("kind") == "divine":
            if math.hypot(p.x - WARDEN_POS[0], p.y - WARDEN_POS[1]) < NPC_RADIUS:
                return ("npc", "warden")
        return None

    def interact(self):
        target = self.nearby()
        if target is None:
            return None
        if target[0] == "hut":
            return target[1]
        if target[1] == "archivist":
            self.script.append(("choice", "The Archivist", [
                (T("dialogue.archivist_talk"), self._archivist_talk),
                (T("dialogue.archivist_training"), self.start_tutorial),
                (T("dialogue.archivist_leave"), lambda: None)]))
        else:
            story = content.story()
            self.say(story["floors"]["sanctum"]["boss"])
            if self.state.final_god:
                self.say(content.story()["divine_choice"][
                    self.state.final_god.replace("god_", "")])
        return None

    def _archivist_talk(self) -> None:
        a = content.story()["npc_dialogue"]["archivist"]
        g = self.state.guardians
        key = ("after_court" if g >= 3 else "after_archive" if g >= 2 else
               "after_vault" if g >= 1 else "first")
        self.say(a[key], "The Archivist")

    # ------------------------------------------------------------ tutorial
    def start_tutorial(self) -> None:
        if self.state.floor >= 0:
            return
        self.tutorial = 0
        self.tut_dist = 0.0
        self.tut_hp = self.player.hp
        self.tut_gold = self.state.gold

    @property
    def tutorial_step(self):
        if self.tutorial is None:
            return None
        return content.story()["tutorial"]["steps"][self.tutorial]

    def _tutorial_events(self, evs, moved: float) -> None:
        sid = self.tutorial_step["id"]
        kinds = {e.kind for e in evs}
        done = False
        if sid == "move":
            self.tut_dist += moved
            done = self.tut_dist > 80
        elif sid == "attack":
            done = "attack_start" in kinds
        elif sid == "guard":
            done = "guard_up" in kinds or any(
                e.kind == "cast" and e["spell"].key in ("wall", "sling") for e in evs)
        elif sid == "dash":
            done = "dash" in kinds
        elif sid == "spell":
            done = any(e.kind == "cast" and e["spell"].key not in ("wall", "sling") for e in evs)
        if done:
            self.tutorial_advance()

    def tutorial_ack(self) -> None:
        if self.tutorial_step is not None and self.tutorial_step["id"] in ("interact", "finish"):
            self.tutorial_advance()

    def tutorial_advance(self) -> None:
        self.tutorial += 1
        if self.tutorial >= len(content.story()["tutorial"]["steps"]):
            self.end_tutorial(completed=True)

    def end_tutorial(self, completed: bool = False) -> None:
        if self.tutorial is None:
            return
        self.tutorial = None
        self.player.hp = self.tut_hp            # safe practice: no persistent loss
        self.state.gold = self.tut_gold
        if completed:
            self.state.tutorial_done = True
            self.toast(T("dialogue.tutorial_complete"))
        self.save()
