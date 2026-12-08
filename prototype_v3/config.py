"""Prototype 0.3 tunables (all numbers are first-pass and experimental)."""

VERSION = "0.3.1"

# Display / timing
LOGICAL_W, LOGICAL_H = 640, 360       # low-resolution world canvas
WINDOW_W, WINDOW_H = 1280, 720        # native UI resolution (resizable)
TARGET_FPS = 60
SIM_DT = 1.0 / 120.0                  # fixed simulation step
MAX_FRAME_DT = 0.25
TILE = 32
WALL = 16
HUD_H = 32
ARENA = (WALL, HUD_H, LOGICAL_W - 2 * WALL, LOGICAL_H - HUD_H - WALL)

# Palette (ART.md) + team colours
BG = (0x17, 0x1B, 0x25)
FLOOR = (0x28, 0x2F, 0x3D)
FLOOR_ALT = (0x30, 0x39, 0x4A)
WALL_COL = (0x56, 0x62, 0x76)
WALL_TOP = (0x6E, 0x7B, 0x90)
WALL_DARK = (0x3A, 0x43, 0x54)
TEXT = (0xED, 0xF1, 0xF7)
TEXT_DIM = (0x9A, 0xA3, 0xB5)
GOLD = (0xE8, 0xBD, 0x72)
ROCK_COL = (0xC4, 0x9A, 0x6C)         # Defense discipline (shields)
PAPER_COL = (0x9C, 0xD8, 0xA9)        # Magic discipline (spells)
SCISSORS_COL = (0x86, 0xB8, 0xF5)     # Weapon discipline (blades)
HOSTILE = (0xFF, 0x5D, 0x5D)
HP_COL = (0xE0, 0x5A, 0x5A)
TEAM_COLS = ((0x5E, 0xC8, 0xF0), (0xF0, 0x7A, 0x5E))   # team 0 cyan, team 1 orange
OPEN_COL = (0xFF, 0xD8, 0x4A)

# Fighters
HP = 100.0
SPEED = 135.0                         # V0.3.1: was 170 (spacing must matter)
COLLIDER_R = 8.0
HURT_R = 7.0
MOVE_MULT = {"windup": 0.35, "active": 0.2, "recovery": 0.5, "guard": 0.45, "cast": 0.3}
GUARD_TURN_RATE = 6.0                 # rad/s: a raised shield turns, it does not snap (V0.3.1)
CAST_TURN_RATE = 6.0                  # rad/s while casting

# Input buffering / cancellation
BUFFER_TIME = 0.20                    # attack / spell / dash presses are remembered this long
CANCEL_POINT = 0.35                   # fraction of recovery before a follow-up may start

# Dash (Defense of the body: evasion is shared by everyone)
DASH_SPEED = 480.0
DASH_TIME = 0.17
DASH_IFRAMES = 0.17
DASH_COOLDOWN = 1.2                   # V0.3.1: was 0.75

# Damage reactions
HITSTUN = 0.22                        # spells; weapons use their stage's own hitstun
KNOCKBACK_DECAY = 9.0

# Guard (Rock): bounded protection
GUARD_MAX = 100.0
GUARD_REGEN = 30.0                    # per second, after GUARD_REGEN_DELAY without blocking/guarding
GUARD_REGEN_DELAY = 0.7
GUARD_RAISE_COST = 0.0
GUARD_BREAK_STAGGER = 1.0             # exposed after the guard meter breaks
PARRY_WINDOW = 0.18                   # first part of raising the guard
PARRY_COOLDOWN = 0.6                  # after a parry window ends unused: no new parry window
PARRY_STAGGER = 0.50                  # attacker exposed after being parried (V0.3.1: was 0.75)
GUARD_MIN_HOLD = 0.15                 # a tapped guard stays up this long (review V3-R03)

# Casting
INTERRUPT_COOLDOWN_FRACTION = 0.5     # interrupted spell goes on half cooldown
