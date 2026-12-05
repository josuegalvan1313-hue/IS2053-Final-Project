"""Simulation tests: movement, collisions, hitboxes, abilities, fusion, enemies,
room transitions, defeat / restart and full scripted runs."""
import math

import pytest

from prototype import config as C
from prototype.rules import (ALLEGIANCES, DEFAULT_LOADOUTS, Ability, Allegiance, Element, Form,
                             Reward)
from prototype.world import Enemy, InputState, Run

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS
DT = C.SIM_DT


def new_run(alleg=Allegiance.UNBLESSED, abilities=None, seed=7):
    return Run(alleg, abilities or DEFAULT_LOADOUTS[alleg], seed=seed)


def step(run, seconds, inp=None):
    inp = inp or InputState()
    for _ in range(int(round(seconds / DT))):
        run.update(DT, inp)


def clear_room(run):
    for _ in range(20000):
        if run.phase != "combat":
            return
        run.debug_clear_enemies()
        run.update(DT, InputState())
    raise AssertionError("room never cleared")


def walk_through_door(run):
    d = run.room.door
    run.player.x, run.player.y = d.x - 20, d.y + d.h / 2
    start = run.room_index
    for _ in range(600):
        run.update(DT, InputState(move=(1.0, 0.0)))
        if run.room_index != start:
            return
    raise AssertionError("door did not lead anywhere")


def place_dummy(run, aff, x, y, hp=500.0):
    """A stationary, already-materialised enemy for hit tests."""
    st = dict(C.ENEMY_STATS[aff.value])
    e = Enemy(x, y, st["collider"], st["hurt"], affinity=aff, hp=hp, max_hp=hp, speed=0,
              stats=st, spawn_timer=0, attack_cd=999)
    e.state = "chase"
    st["attack_range"] = -1          # never attacks
    run.enemies.append(e)
    return e


def open_arena(run):
    """Empty, pillar-free room that stays in combat (waves held back)."""
    run.room.pillars.clear()
    run.enemies.clear()
    run.wave = 0
    run.wave_delay = 1e9


# ----------------------------------------------------------- movement
def test_diagonal_movement_is_normalised():
    run = new_run()
    open_arena(run)
    run.player.x, run.player.y = 200, 120
    step(run, 0.5, InputState(move=(1.0, 1.0)))
    moved = math.hypot(run.player.x - 200, run.player.y - 120)
    assert moved == pytest.approx(C.PLAYER_SPEED * 0.5, rel=0.03)


def test_walls_block_movement():
    run = new_run()
    open_arena(run)
    step(run, 2.0, InputState(move=(-1.0, -1.0)))
    p = run.player
    assert p.x >= C.WALL + p.collider - 0.01
    assert p.y >= C.HUD_H + p.collider - 0.01


def test_dash_is_fast_and_has_cooldown():
    run = new_run()
    open_arena(run)
    run.player.x, run.player.y = 150, 190
    run.update(DT, InputState(move=(1.0, 0.0), dash=True))
    step(run, C.DASH_TIME, InputState(move=(1.0, 0.0)))
    dashed = run.player.x - 150
    assert dashed > C.PLAYER_SPEED * C.DASH_TIME * 2
    assert run.player.dash_cd > 0
    x = run.player.x
    run.update(DT, InputState(dash=True))           # on cooldown: no dash
    assert run.player.dash_time <= 0 and run.player.x == pytest.approx(x)


def test_collider_and_hurtbox_are_independent():
    run = new_run()
    assert run.player.collider != run.player.hurt
    e = run.spawn_enemy(ROCK)
    assert e.collider != e.hurt


# ----------------------------------------------------------- spawning
def test_spawns_are_safe_and_telegraphed():
    for seed in range(15):
        run = new_run(seed=seed)
        hp = run.player.hp
        step(run, 0.5)                              # first wave spawns
        assert run.enemies
        for e in run.enemies:
            d = math.hypot(e.x - run.player.x, e.y - run.player.y)
            assert d >= C.SPAWN_MIN_DIST - 1e-6
            assert not e.active                     # still materialising
        step(run, C.ENEMY_SPAWN_TIME * 0.9)
        assert run.player.hp == hp                  # nothing can hurt during spawn


def test_no_contact_damage_from_overlap():
    run = new_run()
    open_arena(run)
    e = place_dummy(run, ROCK, run.player.x, run.player.y)
    hp = run.player.hp
    step(run, 0.5)
    assert run.player.hp == hp
    assert math.hypot(e.x - run.player.x, e.y - run.player.y) >= e.collider + run.player.collider - 0.5


# ----------------------------------------------------------- abilities
def test_melee_hits_each_target_once_per_activation():
    run = new_run(Allegiance.SCISSORS)               # slot 0 = Scissor Blade
    open_arena(run)
    p = run.player
    e = place_dummy(run, PAPER, p.x + 20, p.y)
    run.update(DT, InputState(aim=(e.x, e.y), fire=(True, False, False)))
    step(run, 0.3, InputState(aim=(e.x, e.y)))
    expected = run.build.slot_power(0) * 2           # Scissors crits Paper
    assert e.max_hp - e.hp == pytest.approx(expected)


def test_immune_target_takes_no_damage_and_shows_feedback():
    run = new_run()                                  # slot 0 = Rock Fists
    open_arena(run)
    p = run.player
    e = place_dummy(run, PAPER, p.x + 20, p.y)
    run.update(DT, InputState(aim=(e.x, e.y), fire=(True, False, False)))
    step(run, 0.2, InputState(aim=(e.x, e.y)))
    assert e.hp == e.max_hp
    assert run.stats["immune_hits"] == 1
    assert any(pu.text == "IMMUNE" for pu in run.popups)


def test_projectile_damage_and_wall_stop():
    run = new_run()                                  # slot 1 = Arcane Slash (ranged Scissors)
    open_arena(run)
    p = run.player
    e = place_dummy(run, PAPER, p.x + 120, p.y)
    run.update(DT, InputState(aim=(e.x, e.y), fire=(False, True, False)))
    step(run, 1.0, InputState(aim=(e.x, e.y)))
    assert e.max_hp - e.hp == pytest.approx(run.build.slot_power(1) * 2)
    assert not run.projectiles


def test_shield_blocks_by_matrix_and_favor_is_capped():
    run = new_run(Allegiance.ROCK)                   # slot 2 = Stone Shield (enhanced)
    open_arena(run)
    run.update(DT, InputState(fire=(False, False, True)))
    s = run.player.shield
    assert s is not None and s.affinity is ROCK
    hp = run.player.hp
    assert run.hit_player(30, (SCISSORS,)) == "blocked"   # rock shield immune to scissors
    assert s.durability == s.max_durability and run.player.hp == hp
    run.hit_player(10, (ROCK,))
    run.hit_player(10, (ROCK,))
    favor_after_cap = run.build.favor
    assert favor_after_cap == pytest.approx(C.FAVOR["block"] * C.FAVOR_BLOCKS_PER_SHIELD)
    run.hit_player(5, (ROCK,))
    assert run.build.favor == favor_after_cap        # no farming one shield


def test_dash_iframes_dodge_and_credit_once():
    run = new_run(Allegiance.SCISSORS)
    open_arena(run)
    run.update(DT, InputState(move=(1.0, 0.0), dash=True))
    hp = run.player.hp
    assert run.hit_player(20, (ROCK,)) == "dodged"
    assert run.hit_player(20, (ROCK,)) == "dodged"
    assert run.player.hp == hp
    assert run.stats["dodges"] == 1
    assert run.build.favor == C.FAVOR["dodge"]


# ----------------------------------------------------------- fusion
def _fusion_run(primary: Ability, donor0: Ability, donor1: Ability, donors=(0,)):
    run = new_run(Allegiance.UNBLESSED)
    for slot, ab in zip(run.build.slots, (donor0, donor1, primary)):
        slot.ability = ab                            # mechanics test: bypass loadout rules
    open_arena(run)
    for d in donors:
        assert run.build.slots[2].fusion_donors.add(d) is None
    return run


def test_enhanced_defense_plus_melee_counter_triggers_once():
    run = _fusion_run(Ability.of(Form.DEFENSE, ROCK), Ability.of(Form.MELEE, PAPER),
                      Ability.of(Form.RANGED, SCISSORS))
    p = run.player
    e = place_dummy(run, ROCK, p.x + 25, p.y)
    run.update(DT, InputState(fire=(False, False, True)))
    assert run.player.shield.counters
    run.hit_player(10, (ROCK,))
    run.hit_player(10, (ROCK,))
    run.hit_player(10, (ROCK,))
    assert len(run.blasts) == 1                      # one counter per activation
    step(run, 0.1)
    donor_power = run.build.donor_power(0)
    assert e.max_hp - e.hp == pytest.approx(donor_power * 2)   # Paper counter crits Rock
    assert run.build.slots[0].ready                  # donor cooldown not consumed


def test_fusion_does_not_recurse_or_consume_donor_cooldown():
    run = _fusion_run(Ability.of(Form.RANGED, PAPER), Ability.of(Form.RANGED, ROCK),
                      Ability.of(Form.MELEE, SCISSORS), donors=(0, 1))
    run.update(DT, InputState(aim=(600, 190), fire=(False, False, True)))
    assert len(run.projectiles) == 2                 # primary + one secondary orb
    assert len(run.melees) == 1                      # secondary slash from slot 2 donor
    assert sum(pr.secondary for pr in run.projectiles) == 1
    assert run.build.slots[0].ready and run.build.slots[1].ready
    step(run, 2.0, InputState(aim=(600, 190)))       # nothing else spawns by itself
    assert not run.projectiles and not run.melees


@pytest.mark.parametrize("primary", [Form.MELEE, Form.RANGED, Form.DEFENSE])
@pytest.mark.parametrize("donor", [Form.MELEE, Form.RANGED, Form.DEFENSE])
def test_all_nine_fusion_pairs_have_defined_behaviour(primary, donor):
    other = Ability.of(Form.RANGED if donor is not Form.RANGED else Form.MELEE, SCISSORS)
    run = _fusion_run(Ability.of(primary, ROCK), Ability.of(donor, PAPER), other)
    run.update(DT, InputState(aim=(600, 190), fire=(False, False, True)))
    secondaries = ([m for m in run.melees if m.secondary] +
                   [pr for pr in run.projectiles if pr.secondary])
    shield = run.player.shield
    if primary is Form.DEFENSE and donor is Form.MELEE:
        assert shield.counters
    elif primary is Form.DEFENSE and donor is Form.DEFENSE:
        assert shield.max_durability > run.build.slot_power(2)
    elif donor is Form.DEFENSE:
        assert shield is not None and shield.secondary
    else:
        assert len(secondaries) == 1
    assert run.stats["fusion_procs"] == 1


# ----------------------------------------------------------- enemies
@pytest.mark.parametrize("aff", [ROCK, PAPER, SCISSORS])
def test_enemy_attacks_are_telegraphed(aff):
    run = new_run()
    open_arena(run)
    p = run.player
    p.x, p.y = 300, 190
    e = run.spawn_enemy(aff)
    e.spawn_timer = 0
    e.x, e.y = p.x + 40, p.y
    e.attack_cd = 0
    hp = p.hp
    run.update(DT, InputState(aim=(e.x, e.y)))
    assert e.state == "windup"
    step(run, e.stats["windup"] * 0.9, InputState(aim=(e.x, e.y)))
    assert p.hp == hp                                # no damage before the telegraph ends
    step(run, 1.2)
    assert p.hp < hp


def test_guardian_shifts_affinity_and_stays_damageable():
    run = new_run(Allegiance.ROCK)
    for _ in range(run.total_rooms - 1):
        clear_room(run)
        run.skip_reward()
        if run.phase == "forbidden":
            run.skip_reward()
        walk_through_door(run)
    assert run.room_is_guardian
    step(run, 0.5)
    g = next(e for e in run.enemies if e.guardian)
    g.attack_cd = 999
    seen = {g.affinity}
    g.spawn_timer = 0
    run.player.hp = 10_000                           # observation only
    for _ in range(4):
        g.shift_timer = 0.01
        g.next_affinity = None
        g.state, g.attack_cd = "recover", 999
        step(run, 0.05)
        seen.add(g.affinity)
    assert len(seen) >= 2
    from prototype.rules import can_damage
    for aff in Element:
        assert can_damage(run.build.abilities, aff)


# ----------------------------------------------------------- run flow
def test_room_transitions_rewards_guardian_and_victory():
    run = new_run(Allegiance.PAPER, seed=3)
    assert run.room_index == 0 and run.phase == "combat"
    for room in range(run.total_rooms - 1):
        clear_room(run)
        assert run.phase == "reward" and len(run.rewards) == 3
        if room == 0:
            assert any(r.kind == "fuse" for r in run.rewards)
        assert run.choose_reward(0)
        assert run.phase == "explore" and run.door_open
        walk_through_door(run)
        assert run.room_index == room + 1 and run.phase == "combat"
    assert run.room_is_guardian
    clear_room(run)
    assert run.phase == "victory"


def test_invalid_reward_choice_does_not_softlock():
    run = new_run()
    clear_room(run)
    assert not run.choose_reward(5)
    run.rewards[0] = Reward("fuse", 2)               # invalid on purpose
    assert not run.choose_reward(0)
    assert run.phase == "reward" and "Cannot" in run.message
    run.skip_reward()
    assert run.phase in ("explore", "forbidden")


def test_unblessed_forbidden_flow():
    run = new_run(Allegiance.UNBLESSED)
    run.build.essence = C.ESSENCE_THRESHOLD - 1
    clear_room(run)                                  # room clear pushes essence over
    assert run.build.forbidden_pending
    assert run.choose_reward(0)
    assert run.phase == "forbidden"
    kinds = {r.kind for r in run.rewards}
    assert kinds <= {"dual", "siphon", "abyssal"} and kinds
    assert run.choose_reward(0)
    assert run.build.forbidden_taken and run.phase == "explore"


def test_defeat_and_restart_reset_temporary_state():
    run = new_run(Allegiance.SCISSORS, seed=11)
    clear_room(run)
    run.choose_reward(0)
    run.build.favor = 50
    run.hit_player(10_000, (ROCK,))
    assert run.phase == "defeat" and run.player.hp == 0
    fresh = Run(run.build.allegiance, run.start_abilities, seed=11)
    assert fresh.phase == "combat" and fresh.room_index == 0
    assert fresh.player.hp == fresh.build.max_hp
    assert fresh.build.favor == 0 and not fresh.build.evolved
    assert all(s.power_mult == 1 and not s.fusion_donors for s in fresh.build.slots)
    assert fresh.stats["kills"] == 0


def test_defeat_freezes_simulation():
    run = new_run()
    run.hit_player(10_000, (ROCK,))
    t = run.time
    step(run, 1.0, InputState(move=(1.0, 0.0)))
    assert run.time == t


# ----------------------------------------------------------- end-to-end
def _autoplay(alleg, seed, limit=400.0):
    from prototype.autoplay import simulate
    return simulate(alleg, seed, limit)


@pytest.mark.parametrize("alleg", ALLEGIANCES)
def test_scripted_pilot_completes_expedition(alleg):
    """Normal mechanics only (no stat edits): each pact's default build can win."""
    run = _autoplay(alleg, seed=1)
    assert run.phase == "victory", (run.phase, run.room_index, run.time)
    assert run.room_index == run.total_rooms - 1
    if alleg is not Allegiance.UNBLESSED:
        assert run.build.favor > 0
    else:
        assert run.build.forbidden_taken


def test_divine_and_forbidden_evolutions_obtainable_in_a_run():
    assert _autoplay(Allegiance.PAPER, seed=2).build.evolved
    assert _autoplay(Allegiance.SCISSORS, seed=2).build.evolved
    assert _autoplay(Allegiance.UNBLESSED, seed=2).build.forbidden_taken
