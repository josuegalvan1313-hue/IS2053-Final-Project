"""Attack data (pure, no pygame): every ability is a moveset of 1-3 stages.

Stage schema (all times in seconds, distances in logical px):
  name        display name of the stage
  shape       arc | ring | thrust | bolt | glyph | ward
  windup      anticipation before the effect appears (movement slowed)
  active      how long the hitbox / effect is live
  recovery    commitment after the active part (dash can cancel it)
  follow      chain window length, opened when the active part ends
  power       damage (or ward durability)
  impact      poise damage (stagger strength) on a successful hit
  knockback   push applied to a damaged target (px/s)
  reach / half_angle      arc and thrust geometry (degrees)
  radius      ring / glyph / bolt radius
  speed, life, pierce, count, spread, homing   bolt parameters
  delay, range            glyph: detonation delay and max cast distance
  lunge       px the player travels forward during the active part
  iframes     True: player is invulnerable during the active part
  parry, reflect, pulse   ward specials (parry window s, reflect bolts, pulse radius on block)
  desc        one-line description used by menus and previews

Numbers are experimental. Modifiers (swift / heavy / reach) are ordinary
equipment changes, applied by `stage_for`.
"""
from __future__ import annotations

import copy

from . import config as C

MOVESETS: dict[str, dict] = {
    # ------------------------------------------------------------------ melee
    "melee_rock": dict(cooldown=0.9, name="Rock Fists", form="Melee",
                       desc="Slow, heavy blows. Strong stagger and knockback.",
                       stages=[
        dict(name="Hammer Fist", shape="arc", windup=0.20, active=0.10, recovery=0.30, follow=0.45,
             power=24, impact=30, knockback=170, reach=34, half_angle=55,
             desc="Wide heavy swing."),
        dict(name="Quake Stomp", shape="ring", windup=0.28, active=0.12, recovery=0.45, follow=0.40,
             power=30, impact=45, knockback=220, radius=46,
             desc="Shockwave all around you."),
    ]),
    "melee_paper": dict(cooldown=0.7, name="Paper Cut", form="Melee",
                        desc="Balanced sweeps that cover a wide angle.",
                        stages=[
        dict(name="Fold Slash", shape="arc", windup=0.12, active=0.10, recovery=0.22, follow=0.40,
             power=17, impact=14, knockback=90, reach=32, half_angle=70,
             desc="Broad slash."),
        dict(name="Crane Sweep", shape="arc", windup=0.14, active=0.12, recovery=0.30, follow=0.40,
             power=20, impact=18, knockback=120, reach=36, half_angle=110, lunge=18,
             desc="Stepping wide sweep."),
    ]),
    "melee_scissors": dict(cooldown=0.55, name="Scissor Blade", form="Melee",
                           desc="Fast, narrow cuts ending in a lunging thrust.",
                           stages=[
        dict(name="Snip", shape="arc", windup=0.06, active=0.08, recovery=0.16, follow=0.35,
             power=13, impact=8, knockback=40, reach=30, half_angle=40,
             desc="Quick narrow cut."),
        dict(name="Cross Cut", shape="arc", windup=0.06, active=0.08, recovery=0.18, follow=0.35,
             power=14, impact=8, knockback=40, reach=30, half_angle=45,
             desc="Second quick cut."),
        dict(name="Lunge Thrust", shape="thrust", windup=0.10, active=0.12, recovery=0.32,
             follow=0.35, power=22, impact=22, knockback=140, reach=44, half_angle=18, lunge=42,
             desc="Forward thrust that closes distance."),
    ]),
    # ------------------------------------------------------------------ ranged
    "ranged_rock": dict(cooldown=1.1, name="Boulder", form="Ranged",
                        desc="One slow, heavy projectile that pierces one foe.",
                        stages=[
        dict(name="Boulder", shape="bolt", windup=0.25, active=0.05, recovery=0.35, follow=0.40,
             power=26, impact=35, knockback=180, speed=190, radius=7, life=1.6, pierce=1,
             desc="Heavy piercing stone."),
    ]),
    "ranged_paper": dict(cooldown=0.9, name="Paper Spell", form="Ranged",
                         desc="Places a glyph that detonates after a delay, then a quick orb.",
                         stages=[
        dict(name="Glyph Mark", shape="glyph", windup=0.15, active=0.05, recovery=0.25, follow=0.55,
             power=22, impact=16, knockback=60, radius=24, delay=0.45, range=170,
             desc="Delayed blast at the cursor."),
        dict(name="Fold Orb", shape="bolt", windup=0.08, active=0.04, recovery=0.22, follow=0.40,
             power=14, impact=8, knockback=40, speed=270, radius=4, life=1.2,
             desc="Quick orb."),
    ]),
    "ranged_scissors": dict(cooldown=0.7, name="Arcane Slash", form="Ranged",
                            desc="Fast crescents; the follow-up fires a twin pair.",
                            stages=[
        dict(name="Crescent", shape="bolt", windup=0.08, active=0.04, recovery=0.20, follow=0.35,
             power=14, impact=8, knockback=30, speed=360, radius=5, life=0.9,
             desc="Fast crescent."),
        dict(name="Twin Crescent", shape="bolt", windup=0.08, active=0.04, recovery=0.30,
             follow=0.35, power=10, impact=6, knockback=30, speed=360, radius=4, life=0.9,
             count=2, spread=10, desc="Two crescents."),
    ]),
    # ------------------------------------------------------------------ defense
    "defense_rock": dict(cooldown=3.2, name="Stone Shield", form="Defense",
                         desc="Sturdy ward that lasts long.",
                         stages=[
        dict(name="Stone Shield", shape="ward", windup=0.05, active=1.8, recovery=0.15, follow=0.40,
             power=40, impact=0, desc="High durability ward."),
    ]),
    "defense_paper": dict(cooldown=2.8, name="Paper Ward", form="Defense",
                          desc="Light ward that reflects hostile projectiles it blocks.",
                          stages=[
        dict(name="Paper Ward", shape="ward", windup=0.05, active=1.4, recovery=0.15, follow=0.40,
             power=28, impact=0, reflect=True, desc="Reflects blocked bolts."),
    ]),
    "defense_scissors": dict(cooldown=1.6, name="Scissor Parry", form="Defense",
                             desc="Brief ward. A hit in its first 0.22 s is parried: "
                                  "halved durability loss and the attacker is exposed.",
                             stages=[
        dict(name="Parry", shape="ward", windup=0.03, active=0.6, recovery=0.12, follow=0.50,
             power=20, impact=0, parry=0.22, desc="Timed parry."),
    ]),
    # ------------------------------------------------------------------ relics (Unblessed)
    "relic_champion": dict(cooldown=0.6, name="Champion's Edge", form="Melee", relic=True,
                           desc="The rival's blade. Its third stage is a riposte dash "
                                "that passes through attacks (invulnerable while active).",
                           stages=[
        dict(name="Edge Cut", shape="arc", windup=0.07, active=0.08, recovery=0.18, follow=0.38,
             power=15, impact=10, knockback=50, reach=32, half_angle=50, desc="Quick cut."),
        dict(name="Turn Cut", shape="arc", windup=0.07, active=0.08, recovery=0.18, follow=0.38,
             power=15, impact=10, knockback=50, reach=32, half_angle=60, desc="Turning cut."),
        dict(name="Riposte Dash", shape="thrust", windup=0.08, active=0.16, recovery=0.30,
             follow=0.35, power=26, impact=30, knockback=160, reach=40, half_angle=22, lunge=70,
             iframes=True, desc="Invulnerable dash-through thrust."),
    ]),
    "relic_archmage": dict(cooldown=0.9, name="Archmage's Codex", form="Ranged", relic=True,
                           desc="The wizard's spellbook. Seeker bolts curve toward the "
                                "nearest foe; the follow-up fans three.",
                           stages=[
        dict(name="Seeker", shape="bolt", windup=0.12, active=0.04, recovery=0.24, follow=0.40,
             power=16, impact=10, knockback=40, speed=220, radius=5, life=1.8, homing=4.0,
             desc="Homing bolt."),
        dict(name="Seeker Fan", shape="bolt", windup=0.14, active=0.04, recovery=0.34, follow=0.35,
             power=10, impact=6, knockback=30, speed=220, radius=4, life=1.8, homing=3.0,
             count=3, spread=18, desc="Three homing bolts."),
    ]),
    "relic_colossus": dict(cooldown=3.0, name="Colossus Core", form="Defense", relic=True,
                           desc="The colossus's core. A heavy ward that releases a "
                                "knockback pulse when it blocks.",
                           stages=[
        dict(name="Core Ward", shape="ward", windup=0.08, active=1.6, recovery=0.15, follow=0.40,
             power=45, impact=0, pulse=52, desc="Pulse on block."),
    ]),
}

BASE_MOVESET = {
    ("Melee", "Rock"): "melee_rock", ("Melee", "Paper"): "melee_paper",
    ("Melee", "Scissors"): "melee_scissors",
    ("Ranged", "Rock"): "ranged_rock", ("Ranged", "Paper"): "ranged_paper",
    ("Ranged", "Scissors"): "ranged_scissors",
    ("Defense", "Rock"): "defense_rock", ("Defense", "Paper"): "defense_paper",
    ("Defense", "Scissors"): "defense_scissors",
}

MODIFIERS = {
    # Ordinary equipment modifiers (numerical changes are allowed for EQUIPMENT,
    # never for divine ranks).
    "swift": dict(label="Swift", desc="Windup and recovery -25%, power -10%."),
    "heavy": dict(label="Heavy", desc="Impact +60%, power +10%, windup +25%."),
    "reach": dict(label="Long", desc="Reach / radius / speed +25%, power -5%."),
}

_SCALED_TIMES = ("windup", "recovery")
_REACH_KEYS = ("reach", "radius", "speed", "range")


def base_cooldown(ms_id: str) -> float:
    return MOVESETS[ms_id]["cooldown"]


def moveset(ms_id: str) -> dict:
    return MOVESETS[ms_id]


def stage_count(ms_id: str) -> int:
    return len(MOVESETS[ms_id]["stages"])


def stage_for(ms_id: str, index: int, modifier: str | None = None, power_mult: float = 1.0,
              enhanced: bool = False) -> dict:
    """A resolved copy of one stage with equipment modifiers applied."""
    st = copy.deepcopy(MOVESETS[ms_id]["stages"][index])
    st.setdefault("follow", 0.4)
    for k in ("impact", "knockback", "lunge", "pierce", "count", "spread", "homing",
              "parry", "pulse"):
        st.setdefault(k, 0)
    st.setdefault("reflect", False)
    st.setdefault("iframes", False)
    if modifier == "swift":
        for k in _SCALED_TIMES:
            st[k] *= 0.75
        st["power"] *= 0.9
    elif modifier == "heavy":
        st["impact"] *= 1.6
        st["power"] *= 1.1
        st["windup"] *= 1.25
    elif modifier == "reach":
        for k in _REACH_KEYS:
            if k in st:
                st[k] *= 1.25
        st["power"] *= 0.95
    st["power"] *= power_mult
    if enhanced:
        st["power"] *= C.ENHANCED_POWER
        st["impact"] *= C.ENHANCED_POWER
    return st
