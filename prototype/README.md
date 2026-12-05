# Prototype 0.1 — Crown of the Three Hands

Experimental feasibility test (task PROTO-01, branch `feature/roguelite-prototype`).
A short 2D top-down action roguelite built in Python 3.12 + Pygame, with original code and
procedural placeholder art. It is **not approved for release** and does not touch
`final_project/`.

Design sources: `BRIEF.md`, `COMBAT.md`, `STORY.md`, `ART.md`, `ACCEPTANCE.md` (this folder).
Actual test commands and results: `TEST_RESULTS.md`.

## Install

Requires Python 3.12 (3.12.3 used for development). From the repository root:

Windows (PowerShell):

```bash
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r prototype/requirements.txt
```

macOS / Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r prototype/requirements.txt
```

`requirements.txt` lists `pygame` (runtime) and `pytest` (tests only).

## Launch

From the repository root:

```bash
python -m prototype
```

Optional flags:

| Flag | Effect |
|---|---|
| `--seed N` | Fixed seed for room layout, enemies and rewards (reproducible runs). |
| `--autoplay` | Demo mode: a scripted pilot plays a Kharos run. Not a human playtest. |
| `--headless` | Use SDL's dummy video driver (no window), for CI / smoke tests. |
| `--frames N` | Quit after N frames (smoke tests). |

The window uses a 640x360 logical canvas, scaled with nearest-neighbour by pygame's
`SCALED` mode (2x = 1280x720 on most screens).

## Controls

| Input | Action |
|---|---|
| W A S D (or arrow keys) | Move (diagonals normalised) |
| Mouse | Aim |
| Left mouse button (or J) | Slot 1 (hold to repeat) |
| Right mouse button (or K) | Slot 2 |
| Q (or L) | Slot 3, the enhanced slot |
| Space | Dash (brief invulnerability, 0.8 s cooldown) |
| Esc | Pause menu: resume, restart, screen-shake toggle, quit to title, quit |
| F3 | Debug overlay: colliders (green), hurtboxes (yellow), friendly effects (cyan), hostile effects (red), solids (magenta), seed/phase |
| 1 / 2 / 3 or click | Pick a reward card. X skips. |
| R (results screen) | Restart expedition with the same pact and starting loadout |
| Enter (results screen) | Choose a new pact |

Menus accept keyboard (arrows, 1-4, Enter, Esc) or mouse. In the loadout screen, Left/Right
or clicking a card cycles through all nine abilities for that slot; right-click cycles back.

## The loop

1. **Title** → **Choose allegiance**: Kharos (Rock), Veyra (Paper), Syth (Scissors) or Unblessed.
2. **Loadout**: put any of the nine abilities in three slots, subject to validation (below).
3. **Expedition**: three randomised combat rooms (two enemy waves each, random pillars) and the
   guardian room (4 rooms total). Clearing a combat room heals 10 HP and shows **three reward
   cards**. After you choose, the gold door on the right opens; walk through it.
4. **Guardian**: the Crown Warden rotates its affinity every 9 s, with a warning, and alternates a radial orb
   burst with a telegraphed slam.
5. **Victory** (separate blessed and unblessed endings) or **Defeat** → results with run stats →
   **R** restarts with a fresh run (all temporary state reset).

## Rules as implemented

All numbers live in `prototype/config.py` and are experimental.

**Damage matrix** (rows attacker, columns target): Rock 1/0/2, Paper 2/1/0, Scissors 0/2/1.
Same element is normal, superior is critical (x2), inferior is immune (0). The player's body is
neutral. Enemies have one marked affinity (shape + letter + colour).
**Mixed elements**: raw damage splits evenly across components; each is evaluated alone and then
summed, with no rounding until display.
**Shields** use the same matrix. An immune component is blocked with no durability loss. Other
components consume durability equal to their effective damage.
**Overflow policy**: if a component's effective damage exceeds the remaining durability, the
shield breaks and the unabsorbed *fraction of that component's raw damage* reaches the body
(re-evaluated against the neutral body). Example: Paper 40 vs a 35-durability Rock shield is 80
effective, so 35 is absorbed and 40 x 45/80 = 22.5 reaches the player.
Each activation damages each target at most once (melee keeps a hit set, orbs die on hit, blasts
resolve once).

**Abilities**: nine catalog abilities share three form implementations:

| Form | Rock | Paper | Scissors | Base stats |
|---|---|---|---|---|
| Melee (M) | Rock Fists | Paper Cut | Scissor Blade | 20 dmg, 0.55 s, 120° arc |
| Ranged (R) | Boulder | Paper Spell | Arcane Slash | 16 dmg, 0.65 s, orb |
| Defense (D) | Stone Shield | Paper Shield | Scissor Parry | 35 durability, 1.5 s, 3 s cd |

**Slots**: three independent cooldowns. Slot 3 is enhanced: power/durability x1.3, cooldown x2
(enhanced melee also reaches 15% further).

**Fusion** (offered as reward cards; the first reward screen always includes one). Slot 1 and/or
slot 2 can be fused into slot 3. When slot 3 fires, its primary form is unchanged and each fused
donor adds one secondary effect at 50% of the donor's base effect, using the donor's elements.
The donor's cooldown is not consumed. Secondaries are created only inside the activation, so they
can never trigger other fusions (no recursion). All nine primary × donor pairs are defined:

| Slot 3 primary \ donor | Melee donor | Ranged donor | Defense donor |
|---|---|---|---|
| Defense | one counter burst (radius 48) on the first successful block of that shield | one secondary orb on activation | +50% donor durability added to the shield |
| Melee / Ranged | one secondary wider slash | one secondary orb at ±12° | short (1 s) guard shield, never replacing an active one |

**Loadout validation** (enforced at the loadout screen and on every reward):
- Two different offensive (melee/ranged) elements are required. Every affinity is immune to exactly
  one element, so any valid loadout can damage every enemy and every guardian phase. An
  exhaustive test checks all 729 loadouts × 4 pacts.
- Kharos: must equip a Defense ability. Veyra: must equip a Ranged ability. Syth: no Ranged
  abilities (melee offense; a parry is allowed). Unblessed: no extra rules.
- Defense-only builds are impossible (they have no offensive elements). Fusion is never counted
  toward coverage.

**Blessings, Divine Favor and evolution** (favor bar in the HUD, threshold 100, one evolution per run):

| Pact | Base bonus | Favor from | Evolution |
|---|---|---|---|
| Kharos | +20 max HP, shields +20% | meaningful blocks (+15, max 2 per shield) | shields +60%, +0.5 s duration |
| Veyra | ranged +10% | elemental crits (+3), fusion hits (+4) | ranged +35%, fusion strength 75% |
| Syth | +12% move speed | melee hits that deal damage (+2.5), dash dodges (+10, once per dash) | +25% speed, dash cooldown -40% |

All patrons also give +15 favor per cleared room. Immune hits never give favor.

**Unblessed / Dungeon Essence**: +3 per kill, +30 per cleared room, threshold 60. Reaching it
offers one **forbidden upgrade** after that room's normal reward: *Dual Affinity* (one offensive
ability gains a second element; damage splits), *Essence Siphon* (heal 3 per kill) or *Abyssal Edge*
(+15% damage). Shields cannot become dual.

**Rewards** (three cards from different categories when possible): Empower (+20% power),
Quicken (-15% cooldown), Attune (change a slot's element; must keep the loadout valid), Fuse,
Vitality (+20 max HP and heal). Only valid cards are offered. If the pool were ever empty, *Recover*
(heal 35) fills in. Invalid choices are refused with a message, and **X** skips. The reward screen
cannot softlock.

**Enemies** (no contact damage; spawns are telegraphed for 0.9 s, harmless, and at least 150 px
from the player):
- Rock **Bulwark** (hexagon block): slow, slam with a red ring that fills before it hits.
- Paper **Scribe** (folded kite): keeps distance; a red aim line telegraphs an orb.
- Scissors **Shear** (double chevron): fast; a red lane telegraphs its lunge.
- **Crown Warden** guardian (ringed, crowned): 700 HP, affinity shift with a flashing next glyph,
  radial burst, slam, and faster recovery below 50% HP.

## Architecture

| Module | Role |
|---|---|
| `config.py` | Every tunable number, the palette, and the story text |
| `rules.py` | Pure rules, no pygame: elements, damage/shields, abilities, slots, loadout validation, blessings, favor/essence, rewards |
| `world.py` | Headless simulation, no pygame: input state, bodies, collision, abilities, fusion, enemies, rooms, the `Run` state machine (`combat → reward → [forbidden] → explore → … → victory/defeat`) |
| `render.py` | Procedural drawing: y-sorted sprites anchored at feet, telegraphs, effects, HUD, F3 overlay |
| `app.py` | Pygame window, scenes (title, pact, loadout, play/pause/reward, results), input mapping, fixed 120 Hz timestep |
| `autoplay.py` | Scripted pilot for smoke tests and `--autoplay` |
| `tests/` | pytest suites (`test_rules`, `test_world`, `test_smoke`) |

Each actor has a floor **collider** (movement), a separate **hurtbox** (damage) and a visual that
only the renderer knows about. Rendering reads the state and never changes the rules.

## Tests

```bash
python -m pytest prototype/tests -q
```

The smoke tests set `SDL_VIDEODRIVER=dummy` themselves, so no display is needed. Results of the
latest run are recorded in `TEST_RESULTS.md`.

## Interpretations of the spec (please review)

- **Run length**: BRIEF asks for three randomised rooms plus a guardian; ACCEPTANCE asks for three
  rooms including the guardian. The build has 3 combat rooms + guardian (`COMBAT_ROOMS` in config).
- **Syth "melee-only"** is read as "no Ranged abilities"; Defense (parry) is allowed.
- **Kharos "requires defense equipped"** and **Veyra "optional ranged specialisation"** are
  enforced as "must equip at least one Defense / Ranged ability".
- **Defense + ranged fusion** fires its orb when the shield is raised, not on block. Defense +
  melee fires on the first successful block, as specified.
- **Shields** are omnidirectional while active and use only their primary affinity (no dual-affinity shields).
- **Fusion** is chosen between rooms (reward cards), not at the loadout screen. The first reward
  screen is guaranteed to offer a fusion so the defense+melee synergy can be reached in a run.
- **Guardian immunity**: the guardian rotates affinity, and validated loadouts always contain an
  element that damages the current one.
- Small additions not in the spec: 10 HP heal per cleared room, dash i-frames that count as
  "dodges", enemy knockback on melee hits, and a Recover fallback reward.

## Known limitations

- **No human playtest has been done by Claude.** The scripted pilot wins every tested seed in
  about 40–65 s, but it has perfect reactions. Human run length (target 3–8 min) and difficulty
  are unverified and need owner playtesting.
- Only tested on Linux with the SDL dummy driver (headless). Not run on Windows or with a real
  window or mouse in this environment. Mouse mapping relies on pygame's `SCALED` mode.
- Enemy navigation is naive steering with a simple sidestep, so enemies can briefly snag on pillars.
- Deferred by the spec's scope cuts: Singularity blessing, town, larger maps, saves, skill tree,
  the full 81-fusion matrix (nine form-level pairs are implemented), final gods and art, audio,
  controller support and key rebinding.
- Placeholder art: default pygame font and primitive shapes only. Projectiles are drawn above
  their floor position (with a shadow), and their hit test uses the floor position.
- Balance values (HP, damage, favor rates, thresholds) are first-pass guesses.

## Attribution

Design handoff documents: ChatGPT. Implementation, tests and this README: Claude (Claude Code).
No third-party assets. All graphics are drawn at runtime with pygame primitives and the default font.
