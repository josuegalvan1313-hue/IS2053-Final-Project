"""Tunable constants, palette and prototype text.

Every number here is EXPERIMENTAL (see prototype/COMBAT.md). Change values here
rather than in game logic so balancing stays in one place.
"""

# --------------------------------------------------------------------------
# Display / timing
# --------------------------------------------------------------------------
LOGICAL_W = 640
LOGICAL_H = 360
TARGET_FPS = 60
SIM_DT = 1.0 / 120.0          # fixed simulation step (seconds)
MAX_FRAME_DT = 0.25           # clamp long frames so the sim never spirals

TILE = 32
WALL = 16                     # left/right/bottom wall thickness
HUD_H = 32                    # top wall doubles as the HUD strip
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
SHADOW = (0, 0, 0, 90)

# --------------------------------------------------------------------------
# Player
# --------------------------------------------------------------------------
PLAYER_HP = 100
PLAYER_SPEED = 200.0          # px/s
PLAYER_COLLIDER_R = 7.0       # floor collider (movement)
PLAYER_HURT_R = 6.0           # hurtbox (damage), deliberately a bit smaller
DASH_SPEED = 560.0
DASH_TIME = 0.16
DASH_IFRAMES = 0.20
DASH_COOLDOWN = 0.8
HIT_IFRAMES = 0.35            # brief grace after taking body damage

# --------------------------------------------------------------------------
# Ability forms (base, before slot / blessing modifiers)
# --------------------------------------------------------------------------
MELEE = dict(power=20.0, cooldown=0.55, reach=34.0, half_angle_deg=60.0, active=0.10)
RANGED = dict(power=16.0, cooldown=0.65, speed=280.0, radius=4.0, life=1.4)
DEFENSE = dict(power=35.0, cooldown=3.0, life=1.5, radius=18.0)  # power == durability

ENHANCED_SLOT = 2             # third slot (0-based index)
ENHANCED_POWER = 1.3
ENHANCED_COOLDOWN = 2.0
ENHANCED_REACH = 1.15         # enhanced melee reaches a little further
FUSION_STRENGTH = 0.5         # secondary effect = 50% of donor base effect
FUSION_SECONDARY_OFFSET_DEG = 12.0
FUSION_GUARD_LIFE = 1.0       # offensive + defense donor: short guard shield

# --------------------------------------------------------------------------
# Enemies
# --------------------------------------------------------------------------
ENEMY_SPAWN_TIME = 0.9        # telegraphed materialisation, harmless and inactive
SPAWN_MIN_DIST = 150.0        # never spawn closer than this to the player
ENEMY_STATS = {
    # affinity name: stats
    "Rock": dict(name="Bulwark", hp=70.0, speed=58.0, collider=10.0, hurt=12.0,
                 attack_range=48.0, windup=0.70, recover=1.0, damage=14.0, slam_radius=42.0),
    "Paper": dict(name="Scribe", hp=45.0, speed=72.0, collider=8.0, hurt=10.0,
                  attack_range=190.0, windup=0.60, recover=1.3, damage=10.0,
                  orb_speed=150.0, orb_radius=5.0, keep_away=110.0),
    "Scissors": dict(name="Shear", hp=40.0, speed=96.0, collider=8.0, hurt=10.0,
                     attack_range=110.0, windup=0.50, recover=0.9, damage=12.0,
                     lunge_speed=380.0, lunge_time=0.25),
}
GUARDIAN = dict(name="Crown Warden", hp=700.0, speed=46.0, collider=16.0, hurt=19.0,
                shift_every=9.0, shift_warning=1.6, burst_orbs=10, burst_damage=11.0,
                burst_windup=0.9, slam_damage=16.0, slam_radius=72.0, slam_windup=1.0,
                orb_speed=135.0, recover=1.1)

# --------------------------------------------------------------------------
# Run structure
# --------------------------------------------------------------------------
COMBAT_ROOMS = 3              # randomised rooms before the guardian
ROOM_ENEMIES = (5, 7, 9)      # per combat room (split in two waves)
PILLARS = (2, 4)              # random pillar count range
ROOM_CLEAR_HEAL = 10          # small heal when a combat room is cleared

# --------------------------------------------------------------------------
# Progression: Divine Favor / Dungeon Essence
# --------------------------------------------------------------------------
FAVOR_THRESHOLD = 100.0
FAVOR = {
    "block": 15.0,            # Kharos: meaningful block (max per shield below)
    "crit": 3.0,              # Veyra: elemental critical
    "fusion_hit": 4.0,        # Veyra: fusion secondary that dealt damage
    "melee_hit": 2.5,         # Syth: melee hit that dealt damage
    "dodge": 10.0,            # Syth: dash i-frames avoided a hit (once per dash)
    "room_clear": 15.0,       # all patrons: small reward for clearing a room
}
FAVOR_BLOCKS_PER_SHIELD = 2   # no farming repeated block procs
ESSENCE_THRESHOLD = 60.0
ESSENCE_ROOM_CLEAR = 30.0
ESSENCE_KILL = 3.0

# Reward magnitudes
REWARD_POWER = 0.20           # +20% power
REWARD_HASTE = 0.85           # cooldown x0.85
REWARD_VITALITY = 20          # +max HP and heal
REWARD_RECOVER = 35           # heal (always-valid fallback)
SIPHON_HEAL = 3               # forbidden: heal per kill
ABYSSAL_DAMAGE = 0.15         # forbidden: +15% all damage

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
