"""Background music.

One track plays at a time and loops. Ask for a track by its situation:

    music.play("battle")

Calling it again with the same situation does nothing, so it is safe to call
every frame from the drawing code without restarting the song.

If the computer has no sound card, a file is missing, or the player turned
music off in Settings, every function here quietly does nothing. The game
must never stop working because of audio.
"""
import random
from pathlib import Path

import pygame

FOLDER = Path(__file__).resolve().parent / "assets" / "music"

# Which files play in which situation. Each situation has a list, because a
# situation can have more than one song: when a fight starts the game picks
# one of the battle themes at random, so the same tune is not on every time.
# To swap a song, change a file name here.
TRACKS = {
    "menu": ["menu.ogg"],              # 02 Title Theme
    "hub": ["hub.ogg"],                # 07 Port Town - the town before the dungeon
    "explore": ["explore.ogg"],        # 10 Lost Shrine - walking a floor, no fight
    "shop": ["shop.ogg"],              # 19 Where The Winds Roam
    "battle": ["battle1.ogg",          # 05 Battle 1
               "battle2.ogg",          # 09 Battle 2
               "battle3.ogg"],         # 13 Decisive Battle 1
    "final": ["final.ogg"],            # 21 Final Battle - the god fight only
    "credits": ["credits.ogg"],        # 22 The Final of The Fantasy - the ending
    "victory": ["victory.ogg"],        # 06 Victory!
    "defeat": ["defeat.ogg"],          # 18 Never Give Up
    "training": ["training.ogg"],      # 16 The Calm Before The Storm
}

DEFAULT_VOLUME = 45    # percent; music sits under the game, it should not shout

_ready = False         # True once pygame's mixer started successfully
_enabled = True        # the Settings on/off toggle
_volume = DEFAULT_VOLUME / 100.0
_playing = None        # which situation is currently playing


def start(enabled: bool = True, volume: int = DEFAULT_VOLUME) -> None:
    """Switch the music system on. Safe to call even with no sound card."""
    global _ready, _enabled
    _enabled = enabled
    set_volume(volume)
    try:
        pygame.mixer.init()
        _ready = True
    except pygame.error:
        _ready = False      # no audio device: the game simply stays silent


def set_volume(percent: int) -> None:
    """Set how loud the music is, from 0 (silent) to 100 (full)."""
    global _volume
    _volume = max(0, min(100, int(percent))) / 100.0
    if _ready:
        pygame.mixer.music.set_volume(_volume)


def volume() -> int:
    """How loud the music is right now, as a percentage."""
    return int(round(_volume * 100))


def play(situation: str) -> None:
    """Start looping the track for this situation, if it is not already on."""
    global _playing
    if not _ready or not _enabled or situation == _playing:
        return
    choices = TRACKS.get(situation)
    if not choices:
        return
    path = FOLDER / random.choice(choices)
    try:
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.set_volume(_volume)
        pygame.mixer.music.play(-1)     # -1 means loop forever
    except pygame.error:
        _playing = None                 # missing or unreadable file
        return
    _playing = situation


def set_enabled(on: bool) -> None:
    """Turn music on or off from the Settings menu."""
    global _enabled, _playing
    _enabled = on
    if not _ready:
        return
    if on:
        _playing = None                 # forces the next play() to start a song
    else:
        pygame.mixer.music.stop()
        _playing = None


def stop() -> None:
    global _playing
    if _ready:
        pygame.mixer.music.stop()
    _playing = None
