# Prototype 0.2 — Crown of the Three Hands

Public Bounty branch — Prototype 0.2, an experimental bounty work-in-progress, **not the final academic release**. The original console game in `final_project/` remains untouched.

The current implementation is described below. Historical test evidence: [TEST_RESULTS.md](TEST_RESULTS.md). Detailed internal design and collaboration documents are maintained in the development workspace.

## Install and launch

Python 3.12. From the repository root:

```bash
python -m pip install -r prototype/requirements.txt
```

```bash
python -m prototype
```

On Windows you can create a virtual environment first with `py -3.12 -m venv .venv` and
`.venv\Scripts\Activate.ps1`; on macOS/Linux `python3.12 -m venv .venv` and
`source .venv/bin/activate`.

| Flag | Effect |
|---|---|
| `--seed N` | Reproducible rooms, rosters, bosses, shop offers |
| `--autoplay` | Scripted pilot plays (demo only, not a human playtest) |
| `--covenant kharos\|veyra\|syth\|unblessed` | With `--autoplay`: skip menus |
| `--headless` / `--frames N` | No window / quit after N frames (smoke tests) |

The window opens at 1280x720 and is resizable. The world is drawn on a 640x360 pixel canvas and
scaled by the largest integer factor (letterboxed). All text and menus are drawn at the
window's native resolution, so they are sharp (owner feedback: blurry menus).

## Controls

| Input | Action |
|---|---|
| W A S D / arrows | Move |
| Mouse | Aim (the target panel shows the enemy nearest the cursor) |
| Left mouse / J | Slot 1 |
| Right mouse / K | Slot 2 |
| Q / L | Slot 3 (enhanced) |
| Space | Dash (i-frames; cancels windup or recovery) |
| E | Interact (merchant, forge, shrine, relic) |
| Esc | Pause / close overlay |
| F3 / F4 | Hitbox debug overlay / audio on-off |
| 1-3, click | Pick reward / slot; X skips a reward; T stashes (shop), S stashes (relic) |
| R / Enter (results) | Restart same covenant & starting loadout / choose a new covenant |

Presses are buffered for 0.25 s (dash 0.15 s), so a press made during an attack executes as soon
as it is legal. Holding a button does not auto-repeat: combat is meant to be deliberate.

## The expedition

`Floor 1: Hall → Gallery (elite) → Trial Chamber (boss: Divine Champion or Archmage)` →
`Sanctuary (merchant, forge, shrine/relic altar, rest restores 50% HP)` →
`Floor 2: Undercroft → Reliquary (elite) → Crown Altar (final boss: Colossus)` → results.

After each ordinary room you get one reward card (fusion link with preview, temper an item,
mend, or gold). The first reward screen always offers a fusion. Gold comes from foes, room and
floor clears and bosses. It is fictional, kept within the run, and reset on restart.

## Combat rules

**Elements (unchanged 0/1/2 matrix).** A superior element deals critical (x2), the same element
deals normal damage, and the inferior element is **rejected** (0). There is no general
damage floor.

**Elemental rejection.** When an attack touches a target that rejects all of its elements:
- **Feedback:** grey shards, a dull sound, `REJECTED` and "<affinity> rejects <element> - use
  <counter>", and the counter glyph floats over the enemy.
- **Penalty:** the originating slot gets a bounded extra cooldown (35% of base, clamped to
  0.25–1.2 s). The penalty is resolved **once per activation**, after all of that activation's
  effects (including fusion secondaries and delayed glyphs) have ended.
- **When there is no penalty:**
  - if the activation damaged anything (another target, or the working half of a dual-element
    item);
  - if the slot has been used again since (no stale penalties);
  - for covenant effects, which have no slot.
- **What you keep:** movement, dash and the other slots stay available. The rejection ends the
  current chain.
- **Before you commit:** the target panel shows CRIT / HIT / REJECT / OPENING for every
  equipped slot against the hovered enemy, plus its counter element.

**Skill-based openings.** Enemies have explicitly telegraphed vulnerable windows: after a slam,
while channelling, after a whiffed combo, when a guard drops, or after being parried. These show
a gold cracked ring and `OPEN`. An otherwise rejected component that lands during an opening
breaks through for 50% of its raw share (`OPENING`). Normal and critical components are
unchanged. The check happens at contact time, and enemy guard/parry states are checked first.
**Overpowering (poise-based breakthrough) is deferred**: impact only staggers (interrupts) a foe
on damaging hits.

**Attack stages and chains.**
- **Stages:** every ability is a moveset of 1–3 stages, each with anticipation (windup; movement
  slowed), an active part, recovery, and a follow-up window.
- **Same slot:** inside the window, pressing the same slot plays its next stage (+0.25 s to
  that slot's cooldown).
- **Another slot:** after 35% of the recovery, pressing another ready slot chains into it. If
  the previous action made contact, the chained windup is halved.
- **Limits:** chains cap at 4 actions. They end on timeout, rejection, dash (except Syth's Flow
  Step) or taking damage. Cooldowns still apply, and only stage 1 needs a ready slot.
- **Enhanced finisher:** slot 3 used as a chain step after contact becomes a finisher (+15%
  power, +50% impact).
- **Resonance:** a chained hit of a *different* element on a target marked by the previous
  slot's hit triggers a burst of the mark's element. That burst is evaluated with the matrix, so
  it can be rejected.

| Ability | Identity |
|---|---|
| Rock Fists | slow heavy swing → shockwave around you; high stagger/knockback |
| Paper Cut | broad slash → stepping wide sweep |
| Scissor Blade | two fast narrow cuts → lunging thrust |
| Boulder | slow heavy piercing stone |
| Paper Spell | delayed glyph blast at the cursor → quick orb |
| Arcane Slash | fast crescent → twin crescents |
| Stone Shield | sturdy long ward |
| Paper Ward | light ward that reflects blocked bolts |
| Scissor Parry | short ward; a hit in the first 0.22 s is parried (half durability loss, attacker exposed) |

**Wards.** Wards obey the matrix. Several layers resolve outermost first. Each layer completely
stops the components it is immune to, even on the hit that breaks it. The remaining components
are absorbed **simultaneously**, so component order never changes the result (review R-02).
What passes the last layer reaches the body.

**Enhanced slot and fusion.** Slot 3 has x1.3 power and x2 cooldown. Fusion links (from reward
cards) let slot 1 and/or 2 add a secondary behaviour at 50% of the donor's base effect, with the
**donor's own element** and without using the donor's cooldown. Secondaries are created only
inside the activation, so they cannot recurse.

| Slot 3 \ donor | Melee | Ranged | Defense |
|---|---|---|---|
| Defense | reactive counter strike at the attacker on the first meaningful block | reactive bolt/glyph on the first meaningful block | **second ward layer with the donor's affinity** (fixes R-01) |
| Melee / Ranged | trailing follow-through strike | arcane rider bolt | guard layer during the windup/strike |

**Chains, fusion and forging are separate systems.** Chains are timing-based sequences of
actions. Fusion is how the enhanced slot borrows donor behaviour. Forging changes the item
itself.

## Covenants (binding paths)

Chosen at the start of a run and fixed for the whole run. **Ranks advance only by clearing
dungeon milestones** (the floor-1 boss, then the second room of floor 2), once each and in order.
There is no favor bar and no action counting. Local resources (Resolve, glyph anchors, Flow)
reward execution inside a fight and reset between rooms, but never touch rank.

| Covenant | Allowed forms / rule | Rank 0 | Rank 1 | Rank 2 |
|---|---|---|---|---|
| **Kharos** (Rock): guard, commit, release | Melee + Defense; must equip both | Meaningful blocks store Resolve (max 3, 2 per ward); the next melee hit releases it as a shockwave | A block opens a 0.6 s counter window: a melee started in it drops the ward and strikes with no windup | The enhanced slot consumes Resolve: melee becomes a fortified quake, ranged a charged piercing shot, defense a ward that strikes back on every block |
| **Veyra** (Paper): prepare, connect, release | Ranged + Defense; at least 2 Ranged | Spells leave glyph anchors (max 2, 5 s); a different ability touching one detonates it | The next spell links two anchors into a 2.5 s ley line | The enhanced spell consumes the anchors and echoes itself from each (max 2) |
| **Syth** (Scissors): react, reposition, chain | Melee + Defense; at least 2 Melee | A dodge through an attack or a parry opens Flow (1 s): the next ability skips its windup and starts at its follow-up stage for free | After a chained hit, Dash becomes a Flow Step that keeps the chain | After 2+ chained hits, the enhanced slot becomes a finisher striking with the chain's elements and exposing foes |

Every rank adds a new interaction and keeps the previous ones. None of them is a percentage
buff. Equipment can still carry ordinary numeric modifiers. Blessed players only see
covenant-compatible shop items, cannot absorb fragments, and get no boss relics.

**Unblessed (claim, consume, shape).** No patron and no ranks, and no restrictions on equipment.
- **Elites** drop named fragments (e.g. "Paper Bulwark Shard"). At the forge, a fragment infuses
  its element into an offensive item for free.
- **Bosses** leave a relic pedestal. Inspect it with E, then equip it to a slot (the replaced
  item goes to the stash), stash it, or leave it and come back. A relic can be claimed only once.
  - Champion → **Champion's Edge**: a 3-stage blade whose riposte dash is invulnerable.
  - Archmage → **Archmage's Codex**: homing seeker bolts and a fan of three.
  - Colossus → **Colossus Core**: a heavy ward that pulses knockback on block.
- **Mid-run use:** the floor-1 relic can be used throughout floor 2. The Colossus core appears
  only after the final victory.

## Sanctuary: merchant and forge

- **Merchant:** 3–4 seeded, covenant-compatible offers with prices, stage timings and a damage
  preview against every affinity. Each "Slot n" buy button is disabled with a reason when the
  purchase would break the loadout or your covenant's rules, or when you lack gold. You can
  also buy into a 2-item stash. The stash equips for free.
- **Forge** (shown with a before/after preview and cost):
  - change affinity (25 g);
  - add a second affinity to an offensive item (35 g; damage splits evenly, never doubles);
  - change behaviour to Swift, Heavy, Long or Plain (20 g);
  - Unblessed only: fragment infusion (free).
- **Safety:** every transaction is atomic. None can produce an invalid loadout, negative gold or
  a lost item, and you can always leave without buying.

## Enemies and bosses

Fewer, tougher foes per room: 2–3 per wave, at most 2 waves. They hit for 12–18 and have 95–140
HP. **Archetype is independent of affinity**: every enemy shows its affinity glyph and letter.
Every attack has at least 0.4 s of telegraph, nothing attacks while spawning, there is no contact
damage, and AIs read only current positions.
- **Brute:** slam (ring), lane charge; exposed after the slam or a missed charge.
- **Caster:** orb volley (exposed while channelling), a delayed rune on your position, a blink
  when crowded.
- **Skirmisher:** 2-hit lunge combo; a frontal guard stance (BLOCKED, which is not a rejection
  and carries no penalty); exposed when the guard drops or after whiffs.
- **Sentinel (floor 2):** a permanent frontal guard, so you must flank it; sweep and pulse;
  exposed after the sweep.
- **Elites:** x1.5 HP, one extra pattern, and a named fragment.

Bosses keep a fixed affinity for the whole fight, pick patterns from a seeded weighted pool that
never repeats the same pattern 3 times in a row, and change behaviour at 50% HP:
- **Divine Champion** (priority boss): a player-sized rival with 3-hit combos, flanking dashes,
  a guard that blocks melee from the front, and a parry that punishes **ranged** hits from the
  front with a telegraphed counter-lunge. It is exposed when its guard drops, after a whiffed
  combo, and after you parry it. Phase 2 adds a dash-through slash.
- **Archmage:** bolt fans and rune grids with safe gaps, telegraphed teleports, and at most 2
  summoned wisps (they vanish with it). It is exposed while casting and summoning.
- **Colossus** (final): pulse rings, area-denial zones, gapped radial bursts, and a leap with a
  marked landing spot. It has long recovery openings.

## Architecture

| Module | Role (pygame?) |
|---|---|
| `config.py` | all tunables, palette, text |
| `rules.py` | matrix, `resolve_hit` (rejection/openings), layered wards, items/slots, covenant data and restrictions, loadout viability, milestone ranks, rewards, previews (no) |
| `moves.py` | moveset stage data and equipment modifiers (no) |
| `world.py` | one-room simulation: actions/chains/buffer, activations and penalties, fusion, wards, effects, enemy spawn API, event/hook bus (no) |
| `enemies.py` | archetypes, bosses, rosters, relic mapping (no) |
| `covenant_runtime.py` | Kharos / Veyra / Syth mechanics through world hooks (no) |
| `economy.py` | merchant, forge, stash, relic claims (no) |
| `expedition.py` | `Run`: floors, hub, rewards, milestones, drops, victory/defeat (no) |
| `ui.py`, `render.py`, `audio.py`, `app.py` | display transform and native UI, world renderer and particles, procedural sounds, scenes and input (yes) |
| `autoplay.py` | scripted pilot and batch report |

Implementation process: the lead (Claude) wrote the shared core and its interfaces first. Three
parallel Claude subagents then built `enemies.py`, `covenant_runtime.py` and the UI layer
against those interfaces, each in its own files, and the lead integrated and tested the result.

## Design interpretations (please review)

- **Run structure:** 2 floors, 6 fights plus the sanctuary. The first rank comes after the
  floor-1 boss, the second after floor 2's second room, so it matters in the final fight.
- **Covenant forms:** Kharos is Melee+Defense with both required. Veyra is Ranged+Defense with
  at least 2 Ranged. Syth is Melee+Defense with at least 2 Melee (parry allowed).
- **Defense + ranged fusion** now fires **on block** (COMBAT_V02 suggested on-block; review
  R-07). The 0.1 "fires on activation" behaviour was replaced.
- **Parry:** the parry window still obeys the matrix. It halves durability loss and exposes the
  attacker; it is not a universal deflect.
- **Rewards:** the 0.1 random forbidden percentage buffs and the Divine Favor bar are removed.
  Review R-06 (forbidden-skip UX) no longer applies.
- **Strike obstacles (R-04):** melee strikes and rings do not hit through pillars (line of sight
  from the strike origin). Bolts collide using 60% of their radius.
- **Additions not in the specs:**
  - room-clear heal 8 HP and sanctuary rest 50% (in the spirit of the original inn);
  - staggered foes cannot guard or parry;
  - doors open 0.6 s after a clear and need a deliberate step; walking out on an unclaimed
    relic warns once (found by scripted runs: players at the door left relics behind);
  - resonance marks for cross-element chains;
  - the enhanced finisher bonus;
  - covenant HUD resources.

## Deferred / not implemented

- **Overpowering** (a poise-based immunity breakthrough). Impact staggers only.
- **Combat scope:** the Singularity blessing and defense-only builds; dual-affinity wards; a
  per-item inventory beyond the 2-slot stash.
- **Progression scope:** more than 2 covenant ranks; an expedition longer than 2 floors.
- **Presentation:** a visual-only hit-stop; final sprites, music and controller support.
- **Persistence:** permanent progression or saves.

## Known limitations

- **No human playtest of 0.2 has been done.** Balance numbers are first-pass guesses.
- **Scripted-pilot results** (`TEST_RESULTS.md`) are only a feasibility check. The pilot reacts
  perfectly to telegraphs, but it plays melee crudely, doesn't use chains on purpose, and
  ignores covenant mechanics. Melee covenants (Kharos and Syth) lose more often with it than the
  ranged paths.
- **Tested headless on Linux only.** No real window, mouse or DPI scaling was checked on
  Windows.
- **Enemy weaknesses:**
  - Brute and Skirmisher may repeat one pattern when only one fits the distance.
  - The Colossus leap ignores pillars on its path.
  - Frontal guards treat ley-line damage as coming from angle 0.
- **Audio** is simple procedural tones, and is silent if the mixer is unavailable.

## Attribution

Design: ChatGPT (spec docs) and the owner. Implementation, tests and this README: Claude
(Claude Code), with parallel Claude subagents for enemies, the covenant runtime and the UI.
No third-party assets: all graphics are pygame primitives, the font is pygame's default, and
the sounds are generated at runtime.
