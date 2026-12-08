# Crown of the Three Hands — V1.0 playtest build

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

Try the tutorial, a covenant, a store/workshop/library hut, a guardian, save and continue, and the final stages if time allows. Please report your route, level, gear, expected behavior, actual behavior and screenshots or traceback if there is a bug. Avoid sharing personal save information publicly.

Saves are local, under %LOCALAPPDATA%/CrownOfTheThreeHands/save.json on Windows. Quitting during combat restores the last safe checkpoint. New Game can overwrite the active save after confirmation. An interruption before claiming a guardian relic may currently lose the reward choice; complete the reward dialogue before quitting.

## Test and credit notes

Developer implementation commit: 55f8ba2. Claude reported 127 passing tests in a headless Linux environment, including campaign traversal with test-only victory shortcuts and one real combat smoke. No independent Windows or human balance test yet. This public transfer verifies file integrity, not runtime. Optional visual polish, audio and some spells/runes are unfinished. To run tests: python -m pytest -q prototype_v3/tests.

Bounty design, narrative and art preparation by project owner with ChatGPT assistance; implementation and historical testing by Claude Code. See prototype_v3/LICENSES.md for asset provenance. The course core is unchanged.
