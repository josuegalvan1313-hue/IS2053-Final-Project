# Third-party assets

Everything else in this repository is original work by the project team.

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

### Open question for the team

This repository is public. Committing the raw tile sheets puts the PNG files
where anyone can download them, which is arguably the "redistribute ... in a
manner that would make some or all of the art files useable to another end
user" that clause 2.2.1 forbids. The licence does not say whether a public
source repository counts; the restriction on distributing source files is
written only into the PREMIUM section (1.1.3), not the free one.

Using the art inside the game is unambiguously allowed. The uncertainty is
only about the public repo. Decide before publishing.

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
- **Licence:** the pack ships `DOCUMENTATION & LICENSE.pdf`. **Its terms have
  not yet been read into this file.** The PDF's text could not be extracted
  with the tools available, so nobody has checked what it permits.

### Open question for the team - READ BEFORE PUBLISHING

This is a commercial music pack and this repository is public. Roughly 50 MB
of `.ogg` files sit in `prototype_v3/assets/music/`. Shipping purchased music
inside a game is normally fine; publishing the raw audio files where anyone
can download them usually is not, and that is exactly what a public GitHub
repository does.

Before this is pushed, somebody must open the pack's
`DOCUMENTATION & LICENSE.pdf` and confirm what it says about redistribution.
If it forbids it - which is the common case for paid music - the options are
to make the repository private, or to keep the audio out of the repository
and have players drop the files in themselves.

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
