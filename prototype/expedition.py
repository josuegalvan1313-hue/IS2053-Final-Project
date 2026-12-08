"""The expedition (one run): floors, rooms, the sanctuary hub, rewards,
milestone-based covenant ranks, Unblessed relics/fragments, victory and defeat.
No pygame.

Run phases:
  combat   fighting the room's waves
  explore  room cleared: door open, pickups/relics can be collected
  reward   choosing one room reward card (overlay)
  relic    inspecting a boss relic (overlay; Unblessed only)
  rank_up  covenant rank presentation (overlay; blessed only)
  hub      the sanctuary between floors (merchant, forge, shrine, exit)
  shop / forge   hub overlays
  victory / defeat
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from . import config as C
from . import economy as E
from . import enemies
from .covenant_runtime import make_runtime
from .rules import (COVENANT_INFO, Build, Covenant, Fragment, Item, Reward, apply_reward,
                    generate_rewards)
from .world import Event, InputState, Pickup, Station, World, make_layout


@dataclass(frozen=True)
class RoomSpec:
    kind: str                 # combat | boss | hub
    floor: int
    label: str
    elite: bool = False


PLAN: tuple[RoomSpec, ...] = (
    RoomSpec("combat", 1, "Floor 1 - Hall"),
    RoomSpec("combat", 1, "Floor 1 - Gallery", elite=True),
    RoomSpec("boss", 1, "Floor 1 - Trial Chamber"),
    RoomSpec("hub", 1, "Sanctuary"),
    RoomSpec("combat", 2, "Floor 2 - Undercroft"),
    RoomSpec("combat", 2, "Floor 2 - Reliquary", elite=True),
    RoomSpec("boss", 2, "Floor 2 - Crown Altar"),
)
# Covenant milestones: clearing these rooms grants the next rank (blessed only).
MILESTONE_AT = {2: "floor1_boss", 5: "floor2_room2"}
OVERLAYS = ("reward", "relic", "rank_up", "shop", "forge", "victory", "defeat")


class Run:
    """One expedition. A restart builds a new Run, so every temporary value resets."""

    def __init__(self, covenant: Covenant, items: list[Item], seed: int | None = None):
        self.seed = seed if seed is not None else random.randrange(1 << 30)
        self.rng = random.Random(self.seed)
        self.start_items = [i.copy() for i in items]
        self.build = Build.new(covenant, items)
        self.runtime = make_runtime(self.build)
        self.hp = float(self.build.max_hp)
        self.room_index = -1
        self.phase = "combat"
        self.time = 0.0
        self.rewards: list[Reward] = []
        self.rewards_taken = 0
        self.offers: list[E.Offer] = []
        self.relic: Pickup | None = None          # relic being inspected
        self.rank_info: tuple | None = None
        self._after_rank = "explore"
        self.message = ""
        self.banners: list[list] = []
        self.events: list = []
        self.totals: dict = {}
        self.boss_kinds: dict[int, str] = {}
        self.enter_room(0)

    # ------------------------------------------------------------ properties
    @property
    def spec(self) -> RoomSpec:
        return PLAN[self.room_index]

    @property
    def total_rooms(self) -> int:
        return len(PLAN)

    @property
    def player(self):
        return self.world.player

    @property
    def enemies(self):
        return self.world.enemies

    @property
    def stats(self) -> dict:
        out = dict(self.totals)
        for k, v in self.world.stats.items():
            out[k] = max(out.get(k, 0), v) if k == "max_chain" else out.get(k, 0) + v
        return out

    @property
    def is_final(self) -> bool:
        return self.room_index == len(PLAN) - 1

    def banner(self, text, color=C.TEXT, life=2.4) -> None:
        self.banners.append([text, life, color])

    def drain_events(self) -> list:
        evs, self.events = self.events, []
        return evs

    # ------------------------------------------------------------ rooms
    def enter_room(self, index: int) -> None:
        if self.room_index >= 0:
            for k, v in self.world.stats.items():
                self.totals[k] = (max(self.totals.get(k, 0), v) if k == "max_chain"
                                  else self.totals.get(k, 0) + v)
            self.hp = self.world.player.hp
            self.events.extend(self.world.drain_events())
        self.room_index = index
        spec = self.spec
        layout = make_layout(self.rng, pillars=2 if spec.kind == "combat" else 0,
                             kind=spec.kind)
        self.runtime.reset_transient()
        self.world = World(self.build, self.rng, layout, hp=self.hp, runtime=self.runtime)
        self.world.on("kill", self._on_kill)
        self.world.on("pickup", self._on_pickup)
        self.waves: list[list[tuple]] = []
        self.door_time = 0.0
        self._relic_warned = False
        self.wave = 0
        self.wave_delay = 0.5
        if spec.kind == "hub":
            self.phase = "hub"
            self.world.door_open = True
            rest = self.build.max_hp * C.SANCTUARY_HEAL      # the sanctuary rest (like the inn)
            self.world.player.hp = self.hp = min(self.build.max_hp, self.hp + rest)
            self.offers = E.generate_offers(self.build, self.rng)
            ax, ay, aw, ah = C.ARENA
            self.world.stations = [
                Station("merchant", ax + aw * 0.3, ay + ah * 0.35, "Merchant  [E]"),
                Station("forge", ax + aw * 0.7, ay + ah * 0.35, "Forge  [E]"),
                Station("shrine", ax + aw * 0.5, ay + ah * 0.75,
                        "Shrine  [E]" if self.build.blessed else "Relic Altar  [E]"),
            ]
            self.banner(C.SANCTUARY_TEXT, C.GOLD, 3.0)
            return
        self.phase = "combat"
        if spec.kind == "boss":
            kind = enemies.boss_for_floor(spec.floor, self.rng)
            self.boss_kinds[spec.floor] = kind
            aff = self.rng.choice(list(enemies.Element))
            self.waves = [[(kind, aff, False)]]
            self.banner(C.GUARDIAN_TEXT if self.is_final else
                        f"{enemies.ARCHETYPES[kind]['name']} awaits", C.GOLD, 2.6)
        else:
            self.waves = enemies.room_roster(spec.floor, index, spec.elite, self.rng)
            self.banner(spec.label, C.TEXT, 1.8)

    def _spawn_wave(self) -> None:
        for kind, aff, elite in self.waves[self.wave]:
            self.world.spawn_enemy(kind, aff, elite=elite)
        self.wave += 1

    # ------------------------------------------------------------ step
    def update(self, dt: float, inp: InputState) -> None:
        for b in self.banners:
            b[1] -= dt
        self.banners = [b for b in self.banners if b[1] > 0]
        if self.phase in OVERLAYS:
            return
        self.time += dt
        self.world.update(dt, inp)
        self.events.extend(self.world.drain_events())
        self.hp = self.world.player.hp
        if self.world.defeated:
            self.phase = "defeat"
            return
        if self.phase == "combat":
            alive = self.world.alive_enemies
            if not alive and self.wave < len(self.waves):
                self.wave_delay -= dt
                if self.wave_delay <= 0:
                    self._spawn_wave()
                    self.wave_delay = 0.8
            elif not alive and self.wave >= len(self.waves):
                self._on_clear()
            return
        # explore / hub
        if inp.interact:
            self.interact()
        if self.world.door_open:
            self.door_time += dt
            d = self.world.layout.door
            if self.door_time >= C.DOOR_GRACE and self.world.player.x > d.x + C.DOOR_DEPTH:
                if any(p.kind == "relic" for p in self.world.pickups) and not self._relic_warned:
                    self._relic_warned = True          # first attempt only warns
                    self.world.player.x = d.x - self.world.player.collider - 1
                    self.banner("A relic still waits here. Walk through again to leave it.",
                                C.UNBLESSED_COL, 3.0)
                else:
                    self.enter_room(self.room_index + 1)

    def _on_clear(self) -> None:
        w = self.world
        w.door_open = True
        spec = self.spec
        self.build.gold += C.GOLD_ROOM_CLEAR
        w.player.hp = min(self.build.max_hp, w.player.hp + C.ROOM_CLEAR_HEAL)
        nxt = "explore"
        if spec.kind == "boss":
            self.build.gold += C.GOLD_BOSS + C.GOLD_FLOOR_CLEAR
            if self.is_final:
                nxt = "victory"
        elif spec.kind == "combat":
            self.rewards = generate_rewards(self.build, self.rng, 3,
                                            require_fusion=self.rewards_taken == 0)
            self.message = C.ROOM_REWARD
            nxt = "reward"
        milestone = MILESTONE_AT.get(self.room_index)
        if milestone and self.build.grant_milestone(milestone):
            rank = self.build.rank
            name, desc = COVENANT_INFO[self.build.covenant]["ranks"][rank]
            self.rank_info = (rank, name, desc)
            self._after_rank = nxt
            self.phase = "rank_up"
            self.events.append(Event("rank_up", dict(rank=rank, name=self.rank_info[1])))
            return
        self.phase = nxt
        if nxt == "explore":
            self.banner("The way forward opens  ->", C.GOLD, 2.5)

    # ------------------------------------------------------------ world hooks
    def _on_kill(self, world: World, ev) -> None:
        e = ev["enemy"]
        if ev.get("dispelled"):
            return
        if e.elite:
            if self.build.blessed:
                world.pickups.append(Pickup("gold", e.x + 8, e.y, C.GOLD_PER_ELITE,
                                            label=f"+{C.GOLD_PER_ELITE} gold"))
            elif e.fragment:
                frag = Fragment(f"{e.affinity.value} {e.fragment}", e.affinity, e.name)
                world.pickups.append(Pickup("fragment", e.x + 8, e.y, 0, frag,
                                            label=frag.name))
        if e.boss and not self.build.blessed and e.kind in enemies.RELIC_OF:
            ms = enemies.RELIC_OF[e.kind]
            relic = Item(ms, (e.affinity,), source="relic")
            world.pickups.append(Pickup("relic", e.x, e.y, 0, (e.kind, relic),
                                        label=relic.base_name + "  [E] inspect", auto=False))

    def _on_pickup(self, world: World, ev) -> None:
        pk = ev["pickup"]
        if pk.kind == "fragment":
            if E.add_fragment(self.build, pk.payload):
                world.popup(pk.x, pk.y - 12, f"Fragment: {pk.payload.name}", C.UNBLESSED_COL)

    # ------------------------------------------------------------ interaction
    def interact(self) -> str | None:
        obj = self.world.nearest_interactable()
        if obj is None:
            return None
        if isinstance(obj, Station):
            if obj.kind == "merchant":
                self.phase = "shop"
            elif obj.kind == "forge":
                self.phase = "forge"
            elif obj.kind == "shrine":
                self.banner(self.shrine_text(), C.GOLD if self.build.blessed else C.UNBLESSED_COL,
                            4.0)
            return obj.kind
        if isinstance(obj, Pickup) and obj.kind == "relic":
            self.relic = obj
            self.phase = "relic"
            return "relic"
        return None

    def shrine_text(self) -> str:
        b = self.build
        info = COVENANT_INFO[b.covenant]
        if b.blessed:
            name, _ = info["ranks"][b.rank]
            return f"{info['title']}: rank {b.rank} ({name}). Ranks follow dungeon milestones."
        return (f"No patron answers. Relics claimed: {len(b.relics_claimed)}. "
                f"Fragments: {len(b.fragments)}.")

    def close_overlay(self) -> None:
        if self.phase in ("shop", "forge"):
            self.phase = "hub"
        elif self.phase == "relic":
            self.relic = None
            self.phase = "explore"

    # ---- rank up
    def confirm_rank(self) -> None:
        if self.phase == "rank_up":
            self.phase = self._after_rank
            self.rank_info = None
            if self.phase == "explore":
                self.banner("The way forward opens  ->", C.GOLD, 2.5)

    # ---- rewards
    def choose_reward(self, i: int) -> bool:
        if self.phase != "reward" or not 0 <= i < len(self.rewards):
            return False
        ok, heal, msg = apply_reward(self.build, self.rewards[i])
        if not ok:
            self.message = f"Cannot take that: {msg}"
            return False
        if heal:
            self.world.player.hp = min(self.build.max_hp, self.world.player.hp + heal)
        self.rewards_taken += 1
        self.rewards = []
        self.phase = "explore"
        self.banner("The way forward opens  ->", C.GOLD, 2.5)
        return True

    def skip_reward(self) -> None:
        if self.phase == "reward":
            self.rewards = []
            self.phase = "explore"

    # ---- shop / forge / stash
    def buy(self, offer_index: int, slot: int | None) -> tuple[bool, str]:
        if self.phase != "shop" or not 0 <= offer_index < len(self.offers):
            return False, "Not available."
        ok, msg = E.buy(self.build, self.offers[offer_index], slot)
        self.message = msg
        return ok, msg

    def forge(self, op: E.ForgeOp) -> tuple[bool, str]:
        if self.phase != "forge":
            return False, "Not at the forge."
        ok, msg = E.apply_forge(self.build, op)
        self.message = msg
        return ok, msg

    def equip_stash(self, index: int, slot: int) -> tuple[bool, str]:
        if self.phase not in ("shop", "forge", "relic", "hub", "explore"):
            return False, "Not now."
        ok, msg = E.equip_from_stash(self.build, index, slot)
        self.message = msg
        return ok, msg

    # ---- relics
    def claim_relic(self, slot: int | None) -> tuple[bool, str]:
        if self.phase != "relic" or self.relic is None:
            return False, "No relic."
        kind, item = self.relic.payload
        ok, msg = E.claim_relic(self.build, item, kind, slot)
        self.message = msg
        if ok:
            self.relic.taken = True
            self.world.pickups = [p for p in self.world.pickups if not p.taken]
            self.events.append(Event("relic_claimed", dict(kind=kind, item=item)))
            self.relic = None
            self.phase = "explore"
            self.banner(f"{C.FORBIDDEN_EVOLUTION}  ({item.base_name})", C.UNBLESSED_COL, 3.0)
        return ok, msg

    def leave_relic(self) -> None:
        self.close_overlay()
