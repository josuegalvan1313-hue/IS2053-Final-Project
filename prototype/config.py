"""Tunable constants, palette and prototype text (Prototype 0.2).

Every number here is EXPERIMENTAL (COMBAT_V02.md / PATHS_V02.md). Change values
here rather than in game logic so balancing stays in one place.
"""

VERSION = "0.2"

# --------------------------------------------------------------------------
# Display / timing
# --------------------------------------------------------------------------
LOGICAL_W = 640               # low-resolution WORLD canvas
LOGICAL_H = 360
WINDOW_W = 1280               # default window; UI text is rendered natively
WINDOW_H = 720
TARGET_FPS = 60
SIM_DT = 1.0 / 120.0          # fixed simulation step (seconds)
MAX_FRAME_DT = 0.25

TILE = 32
WALL = 16
HUD_H = 32                    # top wall strip (HUD is drawn over it at native res)
ARENA = (WALL, HUD_H, LOGICAL_W - 2 * WALL, LOGICAL_H - HUD_H - WALL)  # x, y, w, h

# --------------------------------------------------------------------------
# Palette (ART.md)
# --------------------------------------------------------------------------
BG = (0x17, 0x1B, 0x25)
FLOOR = (0x28, 0x2F, 0x3D)
FLOOR_ALT = (0x30, 0x39, 0x4A)
WALL_COL = (0x56, 0x62, 0x76)
WALL_TOP = (0x6E, 0x7B, 0x90)
WALL_DARK = (0x3A, 0x43, 0x54)
TEXT = (0xED, 0xF1, 0xF7)
TEXT_DIM = (0x9A, 0xA3, 0xB5)
GOLD = (0xE8, 0xBD, 0x72)
ROCK_COL = (0xC4, 0x9A, 0x6C)
PAPER_COL = (0x9C, 0xD8, 0xA9)
SCISSORS_COL = (0x86, 0xB8, 0xF5)
UNBLESSED_COL = (0xB0, 0x7C, 0xE0)
HOSTILE = (0xFF, 0x5D, 0x5D)
FRIENDLY = (0xF4, 0xF7, 0xFF)
HP_COL = (0xE0, 0x5A, 0x5A)
REJECT_COL = (0x8A, 0x8F, 0x9C)    # grey "dead" feedback for rejected hits
OPENING_COL = (0xFF, 0xD8, 0x4A)   # bright gold for openings / breakthroughs
GUARD_COL = (0xC8, 0xD2, 0xE6)     # pale steel for blocked-by-guard feedback
SHADOW = (0, 0, 0, 90)

# --------------------------------------------------------------------------
# Player
# --------------------------------------------------------------------------
PLAYER_HP = 100
PLAYER_SPEED = 175.0          # px/s (slightly slower than 0.1, still responsive)
PLAYER_COLLIDER_R = 7.0
PLAYER_HURT_R = 6.0
DASH_SPEED = 520.0
DASH_TIME = 0.16
DASH_IFRAMES = 0.20
DASH_COOLDOWN = 0.75
HIT_IFRAMES = 0.45            # grace after taking body damage
HITSTUN = 0.18                # body damage interrupts attacks for this long

# --------------------------------------------------------------------------
# Actions, chains and buffering
# --------------------------------------------------------------------------
INPUT_BUFFER = 0.25           # a pressed slot is remembered this long
DASH_BUFFER = 0.15
CHAIN_MAX = 4                 # actions in one chain; then the window closes
CHAIN_CONTACT_WINDUP = 0.5    # windup multiplier for a chained action after contact
CANCEL_POINT = 0.35           # fraction of recovery that must pass before a chain cancel
STAGE_EXTRA_COOLDOWN = 0.25   # each follow-up stage adds this to its slot cooldown
FINISHER_POWER = 1.15         # enhanced slot used as chain step >= 2 after contact
FINISHER_IMPACT = 1.5
MARK_TIME = 1.2               # chain contact marks the target with its element
RESONANCE_RATIO = 0.4         # cross-element chain hit detonates the mark at 40%
MOVE_MULT = {"windup": 0.45, "active": 0.25, "recovery": 0.7}

# Enhanced slot / fusion
ENHANCED_SLOT = 2
ENHANCED_POWER = 1.3
ENHANCED_COOLDOWN = 2.0
FUSION_STRENGTH = 0.5
FUSION_GUARD_LIFE = 0.6       # offense + defense donor: guard layer during the strike

# --------------------------------------------------------------------------
# Elemental rejection and openings
# --------------------------------------------------------------------------
REJECT_PENALTY_RATIO = 0.35   # of the slot's base cooldown
REJECT_PENALTY_MIN = 0.25
REJECT_PENALTY_MAX = 1.2
OPENING_RATIO = 0.5           # immune components deal 50% raw during an opening

# --------------------------------------------------------------------------
# Enemies (shared defaults; behaviours live in enemies.py)
# --------------------------------------------------------------------------
ENEMY_SPAWN_TIME = 1.0
SPAWN_MIN_DIST = 150.0
STAGGER_TIME = 0.7
POISE_REGEN = 12.0            # poise per second when not hit recently

# --------------------------------------------------------------------------
# Economy (fictional in-run gold, reset each run)
# --------------------------------------------------------------------------
GOLD_PER_FOE = 10
GOLD_PER_ELITE = 20
GOLD_ROOM_CLEAR = 10
GOLD_FLOOR_CLEAR = 25
GOLD_BOSS = 40
SHOP_OFFERS = 4
INVENTORY_SIZE = 2
ROOM_CLEAR_HEAL = 8
DOOR_GRACE = 0.6              # door must be open this long before it can be used
DOOR_DEPTH = 4.0              # px the player must step into the doorway
SANCTUARY_HEAL = 0.5           # fraction of max HP restored on reaching the sanctuary

# Rewards (one card after each ordinary room)
REWARD_TEMPER = 0.15          # +15% item power (equipment, not divine)
REWARD_MEND = 30
REWARD_PURSE = 20

# --------------------------------------------------------------------------
# Text (STORY.md, original)
# --------------------------------------------------------------------------
TITLE = "CROWN OF THE THREE HANDS"
INTRO = ("Three hands shaped the world. Their crown awaits below. "
         "Will you accept a pact, or enter on your own terms?")
ROOM_REWARD = "The trial yields a fragment of power. Choose your next step."
DIVINE_EVOLUTION = "Your patron acknowledges your mastery."
FORBIDDEN_EVOLUTION = "The dungeon answers without a god."
GUARDIAN_TEXT = "The crown is not freely given."
BLESSED_VICTORY = "You claim the crown as champion of your chosen patron."
UNBLESSED_VICTORY = "You claim the crown without a pact. Beyond the altar, a sealed path opens."
DEFEAT = "The trial ends. Another expedition awaits."
SANCTUARY_TEXT = "A quiet hall between floors. A merchant and a forge keep their fires lit."
