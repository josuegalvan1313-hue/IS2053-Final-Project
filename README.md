# Crown of the Three Hands — Bounty prototype 0.2

An experimental Python 3.12/Pygame action roguelite based on Rock/Paper/Scissors for IS2053 Programming I.

This branch contains the graphical bounty prototype. The original console game is preserved in `final_project/`; the submitted `main` branch is unchanged. This is a development preview, not a final academic release.

## Play

From the repository root, using Python 3.12:

```powershell
python -m pip install -r prototype/requirements.txt
python -m prototype
```

Watch the scripted player pilot: `python -m prototype --autoplay --covenant veyra`.

See [game guide and controls](prototype/README.md) and [historical test results](prototype/TEST_RESULTS.md). Run `python -m pytest prototype/tests -v -p no:cacheprovider` to verify the build. Prior testing reported 229 passes on Linux headless; this public transfer verifies source integrity, not a new runtime or Windows playtest.

## Original console game

From the repository root: `cd final_project`, then `python game.py`.

## Credits

Original course core preserved. Bounty design by project owner with ChatGPT assistance; prototype implementation and historical tests by Claude Code. Pygame and pytest are dependencies. Prototype graphics and audio are procedural.
