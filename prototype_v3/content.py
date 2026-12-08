"""Read-only access to the authored JSON content (cached)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "content"


@lru_cache(maxsize=None)
def _load(name: str) -> dict:
    return json.loads((ROOT / f"{name}.json").read_text(encoding="utf-8"))


def campaign() -> dict:
    return _load("campaign")


def equipment() -> dict:
    return _load("equipment")


def story() -> dict:
    return _load("story")


def floors() -> list:
    return campaign()["floors"]


def enemy(eid: str) -> dict:
    return campaign()["enemies"][eid]


SPEAKERS = ("Mara", "Orin", "Neri", "Player", "Warden", "Archivist", "The Archivist", "Kharos",
            "Veyra", "Syth", "Bastion", "Scribe", "Scribe of Echoes", "Severed Champion", "Ilyan",
            "Gate Sentinel", "Stone Duelist", "Wandering Script", "Echo Duelist", "Banner Rival",
            "Court Warden")


def pages(lines, default_speaker: str = "") -> list[tuple[str, str]]:
    """Dialogue pages as (speaker, text). Strings with a recognised 'Speaker:' prefix are
    split on the first colon only; objects use their explicit speaker."""
    if lines is None:
        return []
    if isinstance(lines, (str, dict)):
        lines = [lines]
    out = []
    for ln in lines:
        if isinstance(ln, dict):
            out.append((ln.get("speaker", default_speaker), ln.get("text", "")))
            continue
        head, sep, tail = str(ln).partition(":")
        if sep and head.strip() in SPEAKERS:
            out.append((head.strip(), tail.strip()))
        else:
            out.append((default_speaker, str(ln)))
    return out
