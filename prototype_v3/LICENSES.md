# Starter art and provenance
19 original 16x16 pixel sprites drawn programmatically by ChatGPT for Crown of the Three Hands. Source: assets/pixels.json (palette and indexed pixel rows). No external asset files bundled yet. Use and modify in this project. This is static starter art, not final animations.
Use AssetPack from prototype_v3.sprite_assets; image(key, (w,h)) returns a cached pygame Surface or None; draw fallback shape when None. Use keys actors/player, actors/merchant, actors/archivist, actors/warden, props/chest, props/crown, props/portal, props/coin; enemy_sprites maps enemy IDs to actor variants. Theme tiles are tiles/{slate|violet|teal|gold}_{floor|wall}. Render at integer scale, maintain independent world hitboxes. Actor sprites centered/feet-aligned with ground position; draw telegraphs separately. No network required. This original data pack may be used immediately; external CC0 packs in ART_V1.md are optional. If importing assets, retain author, source URL, license and included license file. The starter pack has not yet been integrated into the game or runtime-tested.


Additional original art: three 128x72 pixel-art service backdrops, three hut markers and three guardian palette variants in assets/pixels.json. Use existing AssetPack.image(key, size) for full-screen background and marker art. Backdrops are simple static original illustrations, not third-party wallpaper or polished final artwork. Scale nearest-neighbor; render a dark translucent UI panel above art. No external downloads needed.


# Third-party assets

The note above predates these packs: the game now bundles external art and
music as well as the original ChatGPT-drawn pixel art. Everything not listed
below is original work by the project team.

## Item icons

- **Pack:** Items pack (x16)
- **Author:** Glionox
- **Source:** https://glionox.itch.io/items16
- **Price:** name-your-own-price (free download available)
- **License:** custom terms stated on the pack's itch.io page, quoted in full:
  - "Use as you want in free and commercial projects"
  - "Modify any part of pack, if you need it"
  - "Credits is highly appreciated"
  - "You may not redistribute or resell this pack"

The pack ships no separate LICENSE file; the four lines above are the complete
terms as the author publishes them.

### How we comply

The pack contains 1244 PNG files. Because the author forbids redistributing
the pack, this repository does **not** contain the pack. Only the individual
icons actually used by the game are committed, under `prototype_v3/assets/items/`,
as part of the game rather than as a redistributable asset collection.

Files used so far:

| File | Used for |
|------|----------|
| `item4.png` | Wayfarer's Sword (`swift`) |
| `item175.png` | Astral Spear (`spear`) |
| `item62.png` | Granite Hammer (`heavy`) |
| `item200.png` | Kite Shield (`kite`) |
| `item204.png` | Boulder Wall (`wall`) |
| `item422.png` | Healing Tonic (`tonic`) |

Credit to Glionox is given in this file.

## Dungeon tiles (map floors and walls)

- **Pack:** Free 2D Top Down Pixel Dungeon Asset Pack
- **Author:** CraftPix / Free Game Assets
- **Source:** https://free-game-assets.itch.io/free-2d-top-down-pixel-dungeon-asset-pack
- **Price:** free
- **License:** CraftPix "Freebie Products" licence, section 2 of
  https://craftpix.net/file-licenses/ (the pack's own `license.txt` contains
  only that URL). Relevant terms, quoted:
  - "You are permitted to use the resources in any number of personal and
    commercial projects for yourself or a client."
  - "You can modify the resources according to your requirements and include
    them into works such as game projects"
  - "No attribution or link back to this site is required, however any credit
    will be highly appreciated."
  - "You can NOT resell the art source files (PNG, JPG, EPS, Adobe
    Illustrator, etc) or slightly modified version of the art."
  - "You can not redistribute the art or modified version of the art in a
    manner that would make some or all of the art files useable to another
    end user via the app." The licence then clarifies: "For example, an app
    that uses the art as part of the play of the game is fine."

### Note on the public repository

Using this art inside the game is explicitly permitted: "an app that uses the
art as part of the play of the game is fine." The licence also forbids
redistributing the art "in a manner that would make some or all of the art
files useable to another end user", and does not say whether a public source
repository counts; the ban on distributing source files appears only in the
premium section (1.1.3), not the free one.

Only the two sheets the game actually draws from are included. The pack's
PSD sources, Tiled project files and remaining sheets are not.

Files used:

| File | Used for |
|------|----------|
| `walls_floor.png` | map floor slabs and wall bricks |
| `decorative_cracks_floor.png` | scattered floor cracks and grime |

Only these two sheets are included; the pack's PSD sources, Tiled files and
other sheets are not.

## Music

- **Pack:** xDeviruchi - 16 bit Fantasy & Adventure (2025)
- **Composer:** xDeviruchi
- **Source:** itch.io
- **Licence:** the pack ships `DOCUMENTATION & LICENSE.pdf`. Per the pack's
  terms, the music may be used and shipped with the game provided the whole
  soundtrack is not redistributed. This project uses 12 of the pack's 22
  tracks, listed below, so the complete set is not published here.

Tracks used, and where:

| File in repo | Original track | Used for |
|--------------|----------------|----------|
| `menu.ogg` | 02 - Title Theme | title screen and menus |
| `hub.ogg` | 07 - Port Town | the town hub before the dungeon |
| `explore.ogg` | 10 - Lost Shrine | exploring a floor |
| `shop.ogg` | 19 - Where The Winds Roam | store, workshop, library |
| `battle1.ogg` | 05 - Battle 1 | fights (one of three, picked at random) |
| `battle2.ogg` | 09 - Battle 2 | fights |
| `battle3.ogg` | 13 - Decisive Battle 1 - Don't Be Afraid | fights |
| `final.ogg` | 21 - Final Battle - For Love | the god fight in the sanctum |
| `credits.ogg` | 22 - The Final of The Fantasy | ending and credits |
| `victory.ogg` | 06 - Victory! | encounter won |
| `defeat.ogg` | 18 - Never Give Up | run lost |
| `training.ogg` | 16 - The Calm Before The Storm | training mode |
