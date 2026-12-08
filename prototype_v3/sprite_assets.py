"""Original pixel-art data loader; optional, no external dependency beyond pygame."""
from pathlib import Path
import json

ASSET_ROOT = Path(__file__).resolve().parent / "assets"

class AssetPack:
    """Create and cache nearest-neighbor scaled pygame surfaces from pixel data.
    image(key, size=None) returns Surface or None; use a fallback on None.
    Instantiate after pygame initialization. Never use this for collision.
    """
    def __init__(self, root=ASSET_ROOT):
        self.root = Path(root)
        self._cache = {}
        self._original = {}
        try:
            self.manifest = json.loads((self.root / "pixels.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.manifest = {}

    def image(self, key, size=None):
        import pygame
        dims = None if size is None else (size, size) if isinstance(size, int) else tuple(size)
        cache_key = (key, dims)
        if cache_key in self._cache:
            return self._cache[cache_key]
        if key not in self._original:
            image = None
            sprite = self.manifest.get("sprites", {}).get(key)
            if isinstance(sprite, dict):
                try:
                    rows = sprite["pixels"]
                    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                        raise ValueError("invalid sprite rows")
                    image = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA)
                    for y, row in enumerate(rows):
                        for x, ch in enumerate(row):
                            if ch != ".":
                                image.set_at((x, y), pygame.Color(sprite["palette"][ch]))
                except (KeyError, ValueError, TypeError, pygame.error):
                    image = None
            self._original[key] = image
        image = self._original[key]
        if image is not None and dims is not None and image.get_size() != dims:
            image = pygame.transform.scale(image, dims)
        self._cache[cache_key] = image
        return image
