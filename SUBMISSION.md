# Crown of the Three Hands — submission notes (IS2053 Programming I, Bounty project)

**V1.0 course submission build — owner authorized publication.**
* Branch: `Bounty` in the official IS2053-Final-Project repository.
* Source candidate: `507e88e8dff77835a71a2eff1fecb3dd5d517123` (PKG-004 and PKG-006).

Crown of the Three Hands is a top-down action game written in Python with pygame. A pilgrim
descends beneath the kingdom of Asterfall to find out why its lamps are failing. Along the way
they choose a covenant with one of three gods, or none, and fight through three guardians and a
final divine challenge.

## What you need
* Windows 10/11, macOS or Linux.
* Python 3.12 (3.8–3.13 work; pygame needs a version that has wheels for your system).
* `pygame>=2.5,<3`. `pytest>=8` is only needed for the tests. Both are listed in
  `prototype_v3/requirements.txt`.
* No other installs or network access are needed once the dependencies are installed.

## Run it on Windows (PowerShell)

The official repository is public.

First time:
```powershell
cd $HOME
git clone --branch Bounty https://github.com/josuegalvan1313-hue/IS2053-Final-Project.git
cd IS2053-Final-Project
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r prototype_v3\requirements.txt
.\.venv\Scripts\python.exe -m prototype_v3
```

Existing clone (switch to this build and launch):
```powershell
cd $HOME\IS2053-Final-Project
git fetch origin Bounty
git switch Bounty
git pull --ff-only origin Bounty
.\.venv\Scripts\python.exe -m pip install -r prototype_v3\requirements.txt
.\.venv\Scripts\python.exe -m prototype_v3
```

Optional:
```powershell
.\.venv\Scripts\python.exe -m prototype_v3 --arena               # training arena (duel lab) directly
.\.venv\Scripts\python.exe -m pytest -q prototype_v3\tests         # 213 tests expected to pass
git log -1 --oneline                                               # which build you are running
```

Calling `.venv\Scripts\python.exe` directly avoids the PowerShell execution policy that
blocks `Activate.ps1`. On macOS/Linux use `python3 -m venv .venv`, then
`.venv/bin/python -m pip install -r prototype_v3/requirements.txt` and
`.venv/bin/python -m prototype_v3`. Always run from the repository root.

Saves go to `%LOCALAPPDATA%\CrownOfTheThreeHands\save.json` on Windows and
`~/.local/share/crown-three-hands/save.json` on Linux. Settings are kept in `settings.json`
in the same folder.

## Controls

| Action | Keys |
|---|---|
| Move | WASD or arrow keys |
| Aim | Mouse |
| Attack (hold the combo by pressing again as a swing ends) | Left click, or J |
| Rock slot: hold to guard with a shield (raise just before a hit to parry), or use the Boulder Wall / Runestone Slingshot | Right click; Shift or K also guard with a shield |
| Spells | Q and E |
| Dash | Space |
| Talk / open a hut | F |
| Inventory | Tab |
| Pause / back | Esc |
| Dialogue | Enter, Space or click to continue; Esc skips the block |
| Lantern Lessons (tutorial) | Enter continues an explanation step; Backspace ends the lessons |
| Debug | F3 hitboxes, F5 impact pause |
| Training arena | Same combat keys; Tab is slow motion when spectating; R rematch |

## What is in the game
* **Campaign:** home screen (New game, Continue, Training arena, Settings, Credits, Quit). The
  run is:
  1. covenant choice and intro;
  2. optional, repeatable Lantern Lessons tutorial;
  3. the Lantern Rest hub;
  4. six exploration floors and three guardian arenas (Bastion, the Scribe of Echoes and
     Ilyan, the Severed Champion);
  5. the divine sanctum;
  6. a narrated ending and the credits.
* **Four covenants.** Each has its own rule and its own ending:
  * Kharos (Resolve from defending);
  * Veyra (marks from alternating spells);
  * Syth (Flow from dodges, parries and final strikes);
  * the Unblessed (no god; claim or decline three unique relics and choose which god to
    challenge).

  Blessed routes gain two ranks at the first two guardians.
* **Equipment:**
  * weapons: sword, hammer, spear;
  * Rock tools: Kite Shield, Boulder Wall, Runestone Slingshot;
  * five spells;
  * six workshop runes;
  * three relics.

  Equipment is bought, inscribed and learned at three service huts. Healing tonics heal over
  three seconds and can be drunk mid-fight. Rest is once per area.
* **Encounters:**
  * groups of ordinary foes, with elites;
  * three guardians, each with a phase two;
  * three divine finales, each with three phases.
* **Training arena:** a one-on-one duel lab with four rival personalities, a spectator mode and
  a results screen.
* **Presentation:**
  * pixel-art dungeon tiles and decorations;
  * animated torches;
  * item icons;
  * a twelve-track soundtrack with music settings and volume;
  * scene transitions;
  * a typewriter dialogue overlay.

  Autosave happens at safe points, and quitting mid-fight returns to the last checkpoint.

## Credits
* Game direction and playtesting: Josue Galvan.
* UI, aiming, healing and training; art and audio integration: Chris Martinez (Acor1n /
  Kurusu). This covers the dungeon tiles and decorations, animated torches, item and weapon
  icons, soundtrack and music settings.
* AI-assisted implementation: Claude Code.
* Design, narrative, documentation, review and art support: ChatGPT, with owner direction.
* Third-party assets:
  * item and weapon icons by Glionox (Items pack x16);
  * dungeon tiles, decorations and fire by CraftPix / Free Game Assets (Free 2D Top Down Pixel
    Dungeon Asset Pack);
  * music by Marllon Silva (xDeviruchi), from *16 bit Fantasy & Adventure*.
* Original starter sprites, hut markers and backdrops: drawn programmatically (ChatGPT).

Authors, sources, licence terms and the full list of shipped files are in
`prototype_v3/LICENSES.md`. Art provenance is in `prototype_v3/ART_V1.md`. The same credits
appear in the game's Credits screen.

## Known limitations
* Testing is automated and headless (213 tests on Linux with SDL's dummy video and audio
  drivers). Screens were checked by measured text fit and rendered screenshots at 640x360 and
  1280x720. There has been no human playtest of this exact build and no Windows run by the
  developer AI. A Windows playtest of this exact build has not been independently verified.
* At the smallest window (640x360) small text is dense; larger windows scale cleanly.
* Some menu entries have no icon yet: the slingshot and most spells.
* Known mechanical simplifications. The in-game text describes these honestly:
  * Frost Ring does not slow;
  * parrying a spell does not expose its caster;
  * Veyra's first rank links marks without extra damage.
* **Third-party assets:** the project owner reports permission to distribute the assets has been granted. Original authors, license terms and asset inventory are retained in `prototype_v3/LICENSES.md`. Permission was reported by the owner, not independently verified. Keep the artwork out of AI training or testing datasets.
