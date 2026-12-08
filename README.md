# Crown of the Three Hands — V1.0 + PKG-002 playtest build

IS2053 Programming I bounty project. This is a playable release candidate for teammate testing, not the final submission. The original console game in final_project/ and V0.2 in prototype/ are preserved.

## Quick start (Windows)

Use Python 3.12. Open PowerShell in this repository's root (the folder containing launch_game.bat).

```powershell
python -m pip install -r prototype_v3/requirements.txt
python -m prototype_v3
```

After dependencies are installed, double-click launch_game.bat to launch V1. No online account or external asset download is required. To update a Git clone, use git switch Bounty and git pull.

## Controls

| Input | Action |
|---|---|
| WASD / arrows | Move |
| Mouse | Aim |
| Left mouse | Melee weapon |
| Right mouse | Rock tool (hold shield; other tools activate) |
| Q / E | Two equipped spells |
| Space | Dash |
| F | Interact |
| Tab | Inventory |
| Esc | Pause / close menu |
| F3 | Hitboxes |
| F5 | Toggle hit-stop |

New Game starts the campaign. Training and the optional tutorial explain combat. The old duel laboratory is available via python -m prototype_v3 --arena; spectator mode via --autoplay. The earlier graphical prototype is python -m prototype; the original game is cd final_project then python game.py.

## Playtest focus

Ordinary encounters now contain groups of 3–7 enemies, with elite units in optional fights. Bosses remain 1v1. Try group combat, the tutorial, a covenant, a store/workshop/library hut, a guardian, save and continue, and the final stages if time allows. Healing tonics are carried consumables that restore health over time and stop on damage. Please report your route, level, gear, expected behavior, actual behavior and screenshots or traceback if there is a bug. Avoid sharing personal save information publicly.

Saves are local, under %LOCALAPPDATA%/CrownOfTheThreeHands/save.json on Windows. Quitting during combat restores the last safe checkpoint. New Game can overwrite the active save after confirmation. An interruption before claiming a guardian relic may currently lose the reward choice; complete the reward dialogue before quitting.

## Test and credit notes

PKG-002 implementation: 5e6ffc4; source handoff: ee2ace5. Claude reported 152 passing tests in headless Linux (127 baseline + 25 group tests), including a real multi-enemy combat smoke and test-only victory shortcuts for campaign traversal. The owner approved this playtest transfer after trying the build. Transfer checks verify source-file integrity, not an independent runtime test. Human balance, new map compatibility, artificial turning limits, campaign spell targeting and the previously documented relic persistence issue remain follow-ups. To run tests: python -m pytest -q prototype_v3/tests.

Bounty design and coordination by the project owner with ChatGPT assistance; implementation by Claude Code. Chris Martinez (GitHub Acor1n / Kurusu) contributed UI, aiming, training and healing improvements with Claude assistance; his existing official commits are retained. PKG-002 extends the existing V1 engine with grouped ordinary encounters, elites, spawning, per-enemy controllers and group HUD. See prototype_v3/LICENSES.md for asset provenance. The original course core remains unchanged. This is an approved playtest build, not a declaration that all bugs are fixed.
