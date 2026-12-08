"""Campaign state, transactions and persistence (V1, no pygame).

`GameState` is the single persistent record of a run. Every transaction is a
method returning (ok, message) and never partially applies. Saves are one
versioned JSON file written atomically (temp file + os.replace); live combat
effects are never saved. Settings are stored separately.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import content, gear
from .player_text import t as T

SAVE_VERSION = 1
ROUTES = ("kharos", "veyra", "syth", "unblessed")
GODS = ("god_kharos", "god_veyra", "god_syth")
MAX_TONICS_PER_MAP = 2


def data_dir() -> Path:
    override = os.environ.get("CROWN_SAVE_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "CrownOfTheThreeHands"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "crown-three-hands"


def map_ids() -> list[str]:
    return [f["id"] for f in content.floors()]


@dataclass
class GameState:
    version: int = SAVE_VERSION
    route: str = "unblessed"
    rank: int = 0
    seed: int = 0
    floor: int = -1                    # -1 = hub (Lantern Rest), else index into floors
    pos: list = field(default_factory=list)
    hp: float = 100.0
    max_hp: float = 100.0
    gold: int = 40
    owned: list = field(default_factory=list)
    equipped: dict = field(default_factory=dict)
    learned: list = field(default_factory=list)
    runes: dict = field(default_factory=dict)
    cleared: list = field(default_factory=list)       # encounter ids
    claimed: list = field(default_factory=list)       # treasure / relic / reward ids
    declined: list = field(default_factory=list)      # relic ids declined
    flags: list = field(default_factory=list)         # story flags
    rested: list = field(default_factory=list)        # map ids where rest was used
    tonics: dict = field(default_factory=dict)        # map id -> tonics bought there
    carried_tonics: int = 0                           # unused tonics in the inventory
    guardians: int = 0                                # guardian clears (act unlocks)
    final_god: str = ""
    completed: bool = False
    tutorial_done: bool = False

    # ------------------------------------------------------------ creation
    @staticmethod
    def new(route: str, seed: int | None = None) -> "GameState":
        if route not in ROUTES:
            raise ValueError(route)
        st = content.campaign()["start"]
        s = GameState(route=route, seed=seed if seed is not None else random.randrange(1 << 30),
                      hp=float(st["hp"]), max_hp=float(st["hp"]), gold=int(st["gold"]))
        s.owned = list(st["owned_items"])
        s.learned = list(st["learned_spells"])
        s.equipped = {"weapon": st["weapon"], "rock": st["rock"], "q": st["spells"][0],
                      "e": st["spells"][1]}
        return s

    # ------------------------------------------------------------ queries
    @property
    def map_id(self) -> str:
        return "hub" if self.floor < 0 else map_ids()[self.floor]

    @property
    def act(self) -> int:
        """Stock unlock level: number of guardians defeated (0..3)."""
        return self.guardians

    def flag(self, name: str) -> bool:
        return name in self.flags

    def set_flag(self, name: str) -> bool:
        """Set once; True if it was newly set."""
        if name in self.flags:
            return False
        self.flags.append(name)
        return True

    def loadout(self) -> gear.CLoadout:
        e = self.equipped
        return gear.build_loadout(e["weapon"], e["rock"], (e["q"], e["e"]), self.runes)

    # ------------------------------------------------------------ store
    def store_stock(self) -> list[dict]:
        return [it for it in content.campaign()["shop"]["items"]
                if it.get("slot") in ("weapon", "rock") and it.get("available_act", 0) <= self.act]

    def buy_item(self, item_id: str) -> tuple[bool, str]:
        it = next((i for i in self.store_stock() if i["id"] == item_id), None)
        if it is None:
            return False, T("transactions.unavailable")
        if item_id in self.owned:
            return False, T("transactions.owned")
        if self.gold < it["price"]:
            return False, T("transactions.gold")
        self.gold -= it["price"]
        self.owned.append(item_id)
        return True, T("transactions.buy", item=it["name"])

    def buy_tonic(self) -> tuple[bool, str]:
        """Buy a tonic into the inventory. It is drunk later, via use_tonic()."""
        shop = content.campaign()["shop"]
        price = shop["heal_price"]
        if self.tonics.get(self.map_id, 0) >= MAX_TONICS_PER_MAP:
            return False, T("transactions.tonic_limit")
        if self.gold < price:
            return False, T("transactions.gold")
        self.gold -= price
        self.tonics[self.map_id] = self.tonics.get(self.map_id, 0) + 1
        self.carried_tonics += 1
        return True, T("transactions.buy_tonic", carried=self.carried_tonics)

    def use_tonic(self) -> tuple[bool, str]:
        if self.carried_tonics <= 0:
            return False, T("transactions.no_tonic")
        if self.hp >= self.max_hp:
            return False, T("transactions.full_hp")
        amount = content.campaign()["shop"]["heal_amount"]
        healed = min(float(amount), self.max_hp - self.hp)
        self.hp += healed
        self.carried_tonics -= 1
        return True, T("transactions.tonic_use", amount=f"{healed:.0f}", carried=self.carried_tonics)

    def rest(self) -> tuple[bool, str]:
        shop = content.campaign()["shop"]
        if self.map_id in self.rested:
            return False, T("transactions.rest_used")
        if self.hp >= self.max_hp:
            return False, T("transactions.full_hp")
        if self.gold < shop["rest_price"]:
            return False, T("transactions.gold")
        self.gold -= shop["rest_price"]
        self.rested.append(self.map_id)
        before = self.hp
        self.hp = min(self.max_hp, self.hp + shop["rest_amount"])
        return True, T("transactions.rest", healed=f"{self.hp - before:.0f}")

    def equip_item(self, item_id: str) -> tuple[bool, str]:
        if item_id not in self.owned:
            return False, T("transactions.not_owned")
        slot = gear.item_slot(item_id)
        if slot not in ("weapon", "rock"):
            return False, T("transactions.wrong_slot")
        self.equipped[slot] = item_id
        return True, T("transactions.equip", item=gear.item_name(item_id))

    # ------------------------------------------------------------ workshop
    def rune_options(self, item_id: str) -> list[dict]:
        if item_id not in self.owned or item_id in gear.RELIC_IDS:
            return []
        return [r for r in gear.RUNES.values() if item_id in r["eligible"]
                and r["id"] in gear.IMPLEMENTED_RUNES and r.get("available_act", 0) <= self.act]

    def install_rune(self, item_id: str, rune_id: str) -> tuple[bool, str]:
        r = next((r for r in self.rune_options(item_id) if r["id"] == rune_id), None)
        if r is None:
            return False, T("transactions.rune_unavailable")
        if self.runes.get(item_id) == rune_id:
            return False, T("transactions.rune_installed")
        if self.gold < r["cost"]:
            return False, T("transactions.gold")
        self.gold -= r["cost"]
        self.runes[item_id] = rune_id
        return True, T("transactions.rune_success", rune=r["name"], item=gear.item_name(item_id))

    # ------------------------------------------------------------ library
    def library_stock(self) -> list[dict]:
        return [s for s in content.equipment()["spells"] if s["id"] in gear.SPELLS
                and s.get("available_act", 0) <= self.act]

    def learn_spell(self, spell_id: str) -> tuple[bool, str]:
        s = next((s for s in self.library_stock() if s["id"] == spell_id), None)
        if s is None:
            return False, T("transactions.spell_unavailable")
        if spell_id in self.learned:
            return False, T("transactions.known")
        if self.gold < s["price"]:
            return False, T("transactions.gold")
        self.gold -= s["price"]
        self.learned.append(spell_id)
        return True, T("transactions.learn", spell=s["name"])

    def equip_spell(self, slot: str, spell_id: str) -> tuple[bool, str]:
        if slot not in ("q", "e") or spell_id not in self.learned:
            return False, T("transactions.not_learned")
        other = self.equipped["e" if slot == "q" else "q"]
        if other == spell_id:
            return False, T("transactions.duplicate_spell", slot=("E" if slot == "q" else "Q"))
        self.equipped[slot] = spell_id
        return True, T("transactions.spell_equipped", spell=gear.SPELLS[spell_id].name, slot=slot.upper())

    # ------------------------------------------------------------ rewards
    def claim_gold(self, reward_id: str, amount: int) -> bool:
        if reward_id in self.claimed:
            return False
        self.claimed.append(reward_id)
        self.gold += int(amount)
        return True

    def claim_relic(self, relic_id: str) -> tuple[bool, str]:
        if self.route != "unblessed":
            return False, T("transactions.relic_exclusive")
        if relic_id not in gear.RELIC_IDS or relic_id in self.claimed or relic_id in self.declined:
            return False, T("transactions.relic_unavailable")
        self.claimed.append(relic_id)
        if relic_id == "echo_tome":
            self.learned.append("echo_tome")
        else:
            self.owned.append(relic_id)
            return True, T("transactions.relic_claimed", relic=gear.item_name(relic_id))
        return True, T("transactions.relic_learned")

    def decline_relic(self, relic_id: str) -> None:
        if relic_id not in self.claimed and relic_id not in self.declined:
            self.declined.append(relic_id)

    # ------------------------------------------------------------ serialization
    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "GameState":
        if not isinstance(d, dict) or d.get("version") != SAVE_VERSION:
            raise ValueError("unsupported save version")
        s = GameState(**{k: d[k] for k in GameState.__dataclass_fields__ if k in d})
        validate(s)
        return s


def validate(s: GameState) -> None:
    ids = set(gear.WEAPONS) | set(gear.GUARD_ITEMS) | set(gear.ROCK_ACTIONS)
    if s.route not in ROUTES:
        raise ValueError("route")
    if not -1 <= s.floor < len(map_ids()):
        raise ValueError("floor")
    if not all(i in ids for i in s.owned) or not all(sp in gear.SPELLS for sp in s.learned):
        raise ValueError("ids")
    e = s.equipped
    if set(e) != {"weapon", "rock", "q", "e"} or e["weapon"] not in s.owned \
            or e["rock"] not in s.owned or e["q"] not in s.learned or e["e"] not in s.learned \
            or e["q"] == e["e"]:
        raise ValueError("equipped")
    if any(r not in gear.RUNES for r in s.runes.values()):
        raise ValueError("runes")
    if s.final_god and s.final_god not in GODS:
        raise ValueError("final_god")
    if not (0 < s.hp <= s.max_hp) or s.gold < 0:
        raise ValueError("hp/gold")


# ==========================================================================
# Files
# ==========================================================================
def save_path() -> Path:
    return data_dir() / "save.json"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def write_save(state: GameState) -> None:
    _atomic_write(save_path(), state.to_dict())


def read_save() -> tuple[GameState | None, str]:
    """(state, status) with status 'ok' | 'missing' | 'corrupt'."""
    p = save_path()
    if not p.exists():
        return None, "missing"
    try:
        return GameState.from_dict(json.loads(p.read_text(encoding="utf-8"))), "ok"
    except (OSError, ValueError, TypeError, KeyError):
        return None, "corrupt"


def backup_corrupt_save() -> Path | None:
    p = save_path()
    if not p.exists():
        return None
    dest = p.with_name("save.corrupt.json")
    shutil.copyfile(p, dest)
    p.unlink()
    return dest


def delete_save() -> None:
    p = save_path()
    if p.exists():
        p.unlink()


DEFAULT_SETTINGS = {"music": True, "music_volume": 45, "hitstop": True, "shake": True,
                    "hitboxes": False, "completions": []}


def read_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def write_settings(s: dict) -> None:
    try:
        _atomic_write(settings_path(), s)
    except OSError:
        pass
