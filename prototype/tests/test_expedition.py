"""Expedition flow: rooms, rewards, milestones, hub, relics, restart, softlocks.
Enemies are removed through the world's own kill path so drops/milestones run."""
import math

from prototype import config as C
from prototype.expedition import MILESTONE_AT, PLAN, Run
from prototype.rules import COVENANTS, Covenant, Item, default_loadout
from prototype.world import InputState

DT = C.SIM_DT


def kill_all(run):
    for e in list(run.world.alive_enemies):
        e.hp = 0
        run.world._kill(e)


def clear_combat(run, limit=4000):
    for _ in range(limit):
        if run.phase != "combat":
            return
        kill_all(run)
        run.update(DT, InputState())
    raise AssertionError("room never cleared")


def walk_to(run, x, y, interact=False, limit=1200):
    for _ in range(limit):
        p = run.player
        if math.hypot(x - p.x, y - p.y) < 14:
            break
        run.update(DT, InputState(move=((x - p.x), (y - p.y))))
    if interact:
        run.update(DT, InputState(interact=True))


def leave_room(run):
    d = run.world.layout.door
    start = run.room_index
    run.player.x, run.player.y = d.x - 20, d.y + d.h / 2
    for _ in range(600):
        run.update(DT, InputState(move=(1.0, 0.0)))
        if run.room_index != start:
            return
    raise AssertionError("door did not lead on")


def advance(run):
    """Clear the current room and resolve overlays with default choices."""
    if run.phase == "combat":
        clear_combat(run)
    for _ in range(10):
        if run.phase == "reward":
            run.choose_reward(0)
        elif run.phase == "rank_up":
            run.confirm_rank()
        elif run.phase in ("shop", "forge", "relic"):
            run.close_overlay()
        else:
            break
    if run.phase in ("explore", "hub"):
        leave_room(run)


def test_plan_has_two_floors_hub_and_two_bosses():
    kinds = [s.kind for s in PLAN]
    assert kinds.count("boss") == 2 and kinds.count("hub") == 1
    assert kinds.index("hub") > kinds.index("boss")


def test_full_expedition_reaches_victory_for_every_covenant():
    for cov in COVENANTS:
        run = Run(cov, default_loadout(cov), seed=5)
        for _ in range(len(PLAN) + 2):
            if run.phase == "victory":
                break
            advance(run)
        assert run.phase == "victory", (cov, run.room_index, run.phase)


def test_milestones_grant_ranks_exactly_once_and_only_there():
    run = Run(Covenant.KHAROS, default_loadout(Covenant.KHAROS), seed=2)
    ranks = []
    while run.phase != "victory":
        idx = run.room_index
        if run.phase == "combat":
            clear_combat(run)
        if run.phase == "rank_up":
            ranks.append((idx, run.rank_info[0]))
            run.confirm_rank()
        advance(run)
    assert ranks == [(i, n + 1) for n, i in enumerate(sorted(MILESTONE_AT))]
    assert run.build.rank == 2


def test_actions_alone_never_change_rank():
    run = Run(Covenant.SYTH, default_loadout(Covenant.SYTH), seed=3)
    run.update(DT, InputState())
    for i in range(4000):
        press = (i % 7 == 0, i % 11 == 0, i % 13 == 0)
        run.update(DT, InputState(aim=(400, 190), press=press, dash=i % 50 == 0,
                                  move=(math.sin(i / 50), math.cos(i / 70))))
        if run.phase != "combat":
            break
    assert run.build.rank == 0


def test_unblessed_boss_relic_claim_and_use_in_next_room():
    run = Run(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED), seed=4)
    advance(run)
    advance(run)
    assert run.spec.kind == "boss"
    clear_combat(run)
    relics = [p for p in run.world.pickups if p.kind == "relic"]
    if not relics:          # enemies module may not define a relic for this boss kind
        assert run.boss_kinds[1] not in __import__("prototype").enemies.RELIC_OF
        return
    relic = relics[0]
    walk_to(run, relic.x, relic.y, interact=True)
    assert run.phase == "relic"
    run.leave_relic()                               # leaving keeps it available
    assert run.phase == "explore" and relic in run.world.pickups
    walk_to(run, relic.x, relic.y, interact=True)
    ok, _ = run.claim_relic(0)
    assert ok and run.build.slots[0].item.relic and len(run.build.relics_claimed) == 1
    assert relic not in run.world.pickups
    leave_room(run)                                 # into the sanctuary
    leave_room(run)                                 # floor 2
    assert run.spec.kind == "combat"
    run.player.x, run.player.y = 200, 190
    run.update(DT, InputState(aim=(260, 190), press=(True, False, False)))
    assert run.player.action is not None and run.player.action.item.relic


def test_blessed_boss_leaves_no_relic():
    run = Run(Covenant.VEYRA, default_loadout(Covenant.VEYRA), seed=4)
    advance(run)
    advance(run)
    clear_combat(run)
    assert not [p for p in run.world.pickups if p.kind == "relic"]


def test_elite_fragment_unblessed_gold_blessed():
    for cov, expect in ((Covenant.UNBLESSED, "fragment"), (Covenant.KHAROS, "gold")):
        run = Run(cov, default_loadout(cov), seed=6)
        advance(run)
        assert PLAN[run.room_index].elite
        elite = None
        for _ in range(4000):                  # the elite may be in a later wave
            run.update(DT, InputState())
            elite = next((e for e in run.world.alive_enemies if e.elite), None)
            if elite is not None:
                break
            for e in list(run.world.alive_enemies):
                e.hp = 0
                run.world._kill(e)
        assert elite is not None
        elite.hp = 0
        run.world._kill(elite)
        kinds = [p.kind for p in run.world.pickups]
        assert expect in kinds


def test_hub_shop_and_forge_overlays_can_be_left_without_buying():
    run = Run(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED), seed=7)
    for _ in range(3):
        advance(run)
    assert run.phase == "hub" and run.offers
    gold = run.build.gold
    for kind in ("merchant", "forge"):
        st = next(s for s in run.world.stations if s.kind == kind)
        walk_to(run, st.x, st.y, interact=True)
        assert run.phase in ("shop", "forge")
        run.close_overlay()
        assert run.phase == "hub"
    assert run.build.gold == gold
    leave_room(run)
    assert run.spec.floor == 2


def test_gold_earned_and_carried_and_reset_on_restart():
    run = Run(Covenant.KHAROS, default_loadout(Covenant.KHAROS), seed=8)
    advance(run)
    assert run.build.gold >= C.GOLD_ROOM_CLEAR
    fresh = Run(run.build.covenant, run.start_items, seed=8)
    assert fresh.build.gold == 0 and fresh.build.rank == 0 and fresh.room_index == 0
    assert fresh.hp == fresh.build.max_hp and fresh.build.inventory == []


def test_defeat_then_restart_resets_everything():
    run = Run(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED), seed=9)
    advance(run)
    run.world.hit_player(10_000, (run.build.slots[0].item.primary,))
    run.update(DT, InputState())
    assert run.phase == "defeat"
    fresh = Run(run.build.covenant, run.start_items, seed=9)
    assert fresh.phase == "combat" and fresh.stats["kills"] == 0
    assert all(not s.fusion_donors and s.item.power_mult == 1 for s in fresh.build.slots)


def test_invalid_reward_choice_never_softlocks():
    run = Run(Covenant.SYTH, default_loadout(Covenant.SYTH), seed=10)
    clear_combat(run)
    assert run.phase in ("reward", "rank_up")
    assert not run.choose_reward(9)
    run.skip_reward()
    assert run.phase == "explore"


def test_start_items_are_not_aliased_to_the_build():
    items = default_loadout(Covenant.KHAROS)
    run = Run(Covenant.KHAROS, items, seed=1)
    run.build.slots[0].item.power_mult = 9
    assert items[0].power_mult == 1 and run.start_items[0].power_mult == 1
    assert isinstance(run.start_items[0], Item)


def test_sanctuary_rest_restores_health_once_per_arrival():
    run = Run(Covenant.KHAROS, default_loadout(Covenant.KHAROS), seed=11)
    advance(run)
    advance(run)
    clear_combat(run)
    run.world.player.hp = 20
    for _ in range(5):
        if run.phase == "rank_up":
            run.confirm_rank()
    leave_room(run)
    assert run.phase == "hub"
    assert run.player.hp == min(run.build.max_hp, 20 + run.build.max_hp * C.SANCTUARY_HEAL)


def test_door_needs_grace_and_warns_before_abandoning_a_relic():
    run = Run(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED), seed=4)
    advance(run)
    advance(run)
    d = run.world.layout.door
    run.player.x, run.player.y = d.x - 8, d.y + d.h / 2      # standing at the door
    clear_combat(run)
    assert run.phase == "explore"
    for _ in range(int(C.DOOR_GRACE / DT) - 2):               # drifting right does not exit yet
        run.update(DT, InputState(move=(1.0, 0.0)))
    assert run.room_index == 2
    has_relic = any(p.kind == "relic" for p in run.world.pickups)
    for _ in range(240):
        run.update(DT, InputState(move=(1.0, 0.0)))
        if run.room_index != 2 or run._relic_warned:
            break
    if has_relic:
        assert run.room_index == 2 and run._relic_warned       # first walk-out only warns
        for _ in range(240):
            run.update(DT, InputState(move=(1.0, 0.0)))
            if run.room_index != 2:
                break
    assert run.room_index == 3                                  # leaving stays possible
