"""Tiny procedural sound effects (original, generated at startup).

Uses only the array module and pygame.mixer.Sound(buffer=...). Every failure
(no mixer, no audio device, dummy driver quirks) degrades to silence.
"""
from __future__ import annotations

import math
import random
from array import array

RATE = 22050


def _env(i: int, n: int, attack: float = 0.01) -> float:
    a = max(1, int(n * attack))
    if i < a:
        return i / a
    return max(0.0, 1.0 - (i - a) / max(1, n - a)) ** 2


def _tone(freqs, dur, kind="sine", vol=0.35, noise=0.0, slide=0.0, seed=1):
    rng = random.Random(seed)
    n = int(RATE * dur)
    out = []
    for i in range(n):
        t = i / RATE
        v = 0.0
        for f in freqs:
            f = f * (1 + slide * t / dur)
            ph = 2 * math.pi * f * t
            if kind == "square":
                v += 1.0 if math.sin(ph) >= 0 else -1.0
            elif kind == "tri":
                v += 2 / math.pi * math.asin(math.sin(ph))
            else:
                v += math.sin(ph)
        v /= max(1, len(freqs))
        if noise:
            v = v * (1 - noise) + rng.uniform(-1, 1) * noise
        out.append(v * _env(i, n) * vol)
    return out


RECIPES = {
    "reject": dict(freqs=(70, 92), dur=0.22, kind="square", vol=0.30, noise=0.35, slide=-0.4),
    "hit": dict(freqs=(220,), dur=0.07, kind="tri", vol=0.28, noise=0.4),
    "crit": dict(freqs=(880, 1320), dur=0.16, kind="sine", vol=0.30),
    "opening": dict(freqs=(660, 990, 1320), dur=0.35, kind="sine", vol=0.26, slide=0.15),
    "guard": dict(freqs=(310, 470), dur=0.12, kind="square", vol=0.22, noise=0.2),
    "parry": dict(freqs=(1560, 2340), dur=0.22, kind="sine", vol=0.26),
    "hurt": dict(freqs=(140,), dur=0.18, kind="square", vol=0.30, noise=0.3, slide=-0.5),
    "rank_up": dict(freqs=(392, 494, 587, 784), dur=0.8, kind="sine", vol=0.28, slide=0.05),
    "block": dict(freqs=(240,), dur=0.08, kind="tri", vol=0.22, noise=0.5),
    "penalty": dict(freqs=(180, 120), dur=0.18, kind="square", vol=0.18),
}


class Audio:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.sounds: dict = {}
        self.ok = False
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=RATE, size=-16, channels=1, buffer=512)
            init = pygame.mixer.get_init()
            if not init:
                return
            channels = init[2]
            for name, r in RECIPES.items():
                samples = _tone(**r)
                arr = array("h")
                for v in samples:
                    s = int(max(-1.0, min(1.0, v)) * 32767)
                    for _ in range(channels):
                        arr.append(s)
                self.sounds[name] = pygame.mixer.Sound(buffer=arr.tobytes())
            self.ok = True
        except Exception:      # no audio device / mixer: stay silent
            self.sounds = {}
            self.ok = False

    def play(self, name: str) -> None:
        if not (self.enabled and self.ok):
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        try:
            snd.play()
        except Exception:
            pass

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled
