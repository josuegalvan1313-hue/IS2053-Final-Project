"""Entry point: `python -m prototype_v3` (home screen); `--arena` opens the V3.1 combat lab."""
import sys

from .campaign_app import main

sys.exit(main())
