"""Enemy archetype, boss and roster tests (headless, no pygame)."""
import math
import random

import pytest

from prototype import config as C
from prototype import enemies as EN
from prototype.rules import COVENANTS, Build, Covenant, Element, default_loadout
from prototype.world import InputState, Rect, World, make_layout

DT = C.SIM_DT
ORDINARY = ["brute", "caster", "skirmisher", "sentinel", "wisp"]
BOSSES = ["champion", "colossus", "archmage"]
ALL_KINDS = ORDINARY + BOSSES


def make_world(seed=3, pillars=0, kind="hub"):
    rng = random.Random(seed)
    b = Build.new(Covenant.UNBLESSED, default_loadout(Covenant.UNBLESSED))
    return World(b, rng, make_layout(rng, pillars, kind))


def run(w, seconds, inp_fn=None, each=None):
    for _ in range(int(round(seconds / DT))):
        inp = inp_fn(w) if inp_fn else InputState(aim=(w.player.x + 1, w.player.y))
        w.update(DT, inp)
        if each:
            each(w)


class TeleWatch:
    """Records, for every hostile effect an enemy creates, how long that enemy had
    been continuously publishing telegraphs beforehand."""

    def __init__(self, w):
        self.w = w
        self.run_for: dict[int, float] = {}
        self.records: list[tuple[str, str, float]] = []
        w.on("tick", self._tick)
        for name in ("enemy_strike", "enemy_bolt", "enemy_glyph", "enemy_field"):
            orig = getattr(w, name)
            setattr(w, name, self._wrap(name, orig))

    def _tick(self, w, ev):
        for e in w.enemies:
            self.run_for[e.id] = (self.run_for.get(e.id, 0.0) + ev["dt"]) if e.tele else 0.0

    def _wrap(self, name, orig):
        def wrapped(e, *a, **k):
            self.records.append((e.kind, e.state, self.run_for.get(e.id, 0.0)))
            return orig(e, *a, **k)
        return wrapped


# ---------------------------------------------------------------- telegraphs
@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_attack_is_telegraphed_first(kind):
    w = make_world(seed=11, pillars=0)
    watch = TeleWatch(w)
    w.player.hp = 1e9
    w.spawn_enemy(kind, Element.PAPER)
    run(w, 45.0)
    assert watch.records, f"{kind} never attacked"
    for k, state, tele_time in watch.records:
        assert tele_time >= 0.4 - 2 * DT, (k, state, tele_time)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_enemies_threaten_a_passive_player(kind):
    w = make_world(seed=5)
    hp = w.player.hp
    w.spawn_enemy(kind, Element.ROCK)
    run(w, 25.0)
    assert w.player.hp < hp or w.defeated


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_no_attacks_or_damage_while_spawning(kind):
    w = make_world(seed=2)
    watch = TeleWatch(w)
    e = w.spawn_enemy(kind, Element.SCISSORS)
    hp = w.player.hp
    t = 0.0
    while e.spawn_timer > 0:
        w.update(DT, InputState())
        t += DT
        assert not e.tele or e.spawn_timer <= 0
    assert w.player.hp == hp and not watch.records
    assert t > 0.5


# ---------------------------------------------------------------- openings
@pytest.mark.parametrize("kind", ALL_KINDS)
def test_openings_only_in_defined_windows(kind):
    w = make_world(seed=21)
    w.player.hp = 1e9
    e = w.spawn_enemy(kind, Element.ROCK)
    allowed = EN.ARCHETYPES[kind]["behavior"].OPEN_PATTERNS | {"recover"}
    seen = set()

    def check(w):
        if e.hp > 0 and e.opening > 0:
            assert e.state in allowed, (kind, e.state)
            assert e.status in ("OPEN", "CASTING", "RECOVER"), (kind, e.status)
            seen.add(e.state)
    run(w, 40.0, each=check)
    if EN.ARCHETYPES[kind]["behavior"].OPEN_PATTERNS:
        assert seen, f"{kind} never exposed itself"


def test_opening_lets_rejected_element_break_through():
    w = make_world()
    e = w.spawn_enemy("brute", Element.PAPER)
    e.spawn_timer = 0
    rejected = w.strike_enemy(e, 20, (Element.ROCK,), None)
    assert rejected.rejected and e.hp == e.max_hp
    e.opening = 0.5
    res = w.strike_enemy(e, 20, (Element.ROCK,), None)
    assert res.breakthrough and e.hp == pytest.approx(e.max_hp - 20 * C.OPENING_RATIO)


# ---------------------------------------------------------------- guard / parry
def _front_hit(e, form):
    # attack travelling against the enemy's facing
    return dict(power=10, elements=(Element.ROCK,), form=form, angle=e.facing + math.pi,
                act=None, effect=None, x=e.x, y=e.y)


def test_skirmisher_guard_blocks_front_not_back_and_no_penalty():
    w = make_world()
    e = w.spawn_enemy("skirmisher", Element.SCISSORS, 300, 190)
    e.spawn_timer = 0
    e.guard, e.guard_half_angle, e.facing = 1.0, 70.0, math.pi   # facing the player (left)
    w.player.x, w.player.y = 250, 190
    assert e.ai.incoming(w, e, _front_hit(e, "Melee")) == "guard"
    back = dict(_front_hit(e, "Melee"), angle=e.facing)
    assert e.ai.incoming(w, e, back) is None
    act = w.new_activation(0, "test", (Element.ROCK,))
    act.pending = False
    hp = e.hp
    out = w.strike_enemy(e, 20, (Element.ROCK,), act, angle=0.0)   # travels right = front
    assert out is None and e.hp == hp
    assert any(ev.kind == "guarded" and ev["kind"] == "guard" for ev in w.events)
    assert not any(ev.kind == "rejected" for ev in w.events)
    w.update(DT, InputState())
    assert w.stats["penalties"] == 0 and not act.rejected


def test_champion_guards_melee_and_parries_magic_then_counters():
    w = make_world()
    w.player.hp = 1e9
    w.player.x, w.player.y = 250, 190
    e = w.spawn_enemy("champion", Element.ROCK, 300, 190)
    e.spawn_timer = 0
    ai = e.ai
    e.facing = math.pi
    e.state = "guard"
    ai.history.append("guard")
    ai.gen = ai.pat_guard(w, e)
    next(ai.gen)
    assert e.guard > 0 and e.status == "GUARD"
    assert ai.incoming(w, e, _front_hit(e, "Melee")) == "guard"
    assert not ai.parried_flag
    assert ai.incoming(w, e, _front_hit(e, "Ranged")) == "parry"
    # the counter is telegraphed, then lunges
    statuses = []
    run(w, 1.2, each=lambda w: statuses.append(e.status))
    assert "COUNTER" in statuses
    i = statuses.index("COUNTER")
    assert "ATTACK" in statuses[i:]
    assert statuses[i:].index("ATTACK") * DT >= 0.4 - 2 * DT


def test_champion_guard_drop_is_an_opening():
    w = make_world()
    w.player.hp = 1e9
    e = w.spawn_enemy("champion", Element.ROCK, 300, 190)
    e.spawn_timer = 0
    e.ai.history.append("guard")
    e.state = "guard"
    e.ai.gen = e.ai.pat_guard(w, e)
    seen_open = []
    run(w, 2.6, each=lambda w: seen_open.append(e.opening > 0 and e.status == "OPEN"))
    assert any(seen_open)


def test_player_parry_exposes_attacker():
    w = make_world()
    e = w.spawn_enemy("brute", Element.ROCK, 300, 190)
    e.spawn_timer = 0
    e.ai.gen = e.ai.pat_slam(w, e)
    e.ai.on_parried(w, e)
    assert e.opening > 0 and e.state == "recover" and e.ai.gen is None


# ---------------------------------------------------------------- bosses
def test_champion_pattern_anti_repeat():
    rng = random.Random(0)
    opts = [("combo", 10), ("guard", 1)]
    hist = []
    for _ in range(500):
        hist.append(EN.PatternAI.pick(rng, opts, hist))
    for a, b, c in zip(hist, hist[1:], hist[2:]):
        assert not (a == b == c)


def test_champion_long_fight_never_repeats_three_times():
    w = make_world(seed=8)
    w.player.hp = 1e9
    e = w.spawn_enemy("champion", Element.PAPER)
    run(w, 60.0)
    pats = [h for h in e.ai.history if h != "phase"]
    assert len(pats) > 10
    for a, b, c in zip(pats, pats[1:], pats[2:]):
        assert not (a == b == c)
    assert len(set(pats)) >= 3


@pytest.mark.parametrize("kind", BOSSES)
def test_boss_phase_two_changes_behaviour(kind):
    w = make_world(seed=4)
    w.player.hp = 1e9
    e = w.spawn_enemy(kind, Element.SCISSORS)
    run(w, 3.0)
    e.hp = e.max_hp * 0.45
    run(w, 12.0)
    assert e.ai.phase2
    assert any(ev.kind == "boss_phase" for ev in w.events)


def test_champion_phase_two_unlocks_dash_through():
    w = make_world(seed=6)
    w.player.hp = 1e9
    e = w.spawn_enemy("champion", Element.ROCK)
    e.spawn_timer = 0
    assert all(n != "lunge" for n, _ in e.ai.options(w, e, 150, True))
    e.ai.phase2 = True
    assert any(n == "lunge" for n, _ in e.ai.options(w, e, 150, True))


def test_archmage_summons_never_exceed_two():
    w = make_world(seed=9)
    w.player.hp = 1e9
    e = w.spawn_enemy("archmage", Element.PAPER)
    peak = [0]

    def check(w):
        n = len([o for o in w.enemies if o.summoned_by == e.id and o.hp > 0])
        peak[0] = max(peak[0], n)
        assert n <= 2
    run(w, 90.0, each=check)
    assert peak[0] >= 1


def test_summons_vanish_with_archmage():
    w = make_world(seed=9)
    w.player.hp = 1e9
    e = w.spawn_enemy("archmage", Element.PAPER)
    run(w, 30.0)
    assert any(o.summoned_by == e.id for o in w.enemies)
    w.strike_enemy(e, 1e6, (Element.SCISSORS,), None)
    w.update(DT, InputState())
    assert not w.alive_enemies


@pytest.mark.parametrize("kind", BOSSES)
@pytest.mark.parametrize("cov", COVENANTS)
def test_every_boss_damageable_by_default_loadouts(kind, cov):
    for aff in Element:
        w = make_world()
        e = w.spawn_enemy(kind, aff)
        e.spawn_timer = 0
        e.ai.gen = None
        dealt = 0.0
        for item in default_loadout(cov):
            if item.offensive:
                res = w.strike_enemy(e, 20, item.elements, None)
                dealt += res.total if res else 0.0
        assert dealt > 0, (kind, cov, aff)


@pytest.mark.parametrize("kind", BOSSES)
def test_scripted_boss_kill_completes(kind):
    w = make_world(seed=13)
    w.player.hp = 1e9
    e = w.spawn_enemy(kind, Element.ROCK)
    counter = Element.PAPER
    for _ in range(int(120 / DT)):
        w.update(DT, InputState())
        if e.active and int(w.time / DT) % 30 == 0:
            ang = math.atan2(e.y - w.player.y, e.x - w.player.x)
            w.strike_enemy(e, 25, (counter,), None, angle=ang + math.pi)   # from behind its guard
        if e.hp <= 0:
            break
    assert e.hp <= 0
    assert any(ev.kind == "kill" and ev["enemy"] is e for ev in w.events)


def test_boss_for_floor():
    assert EN.boss_for_floor(2, random.Random(1)) == "colossus"
    seen = {EN.boss_for_floor(1, random.Random(s)) for s in range(20)}
    assert seen == {"champion", "archmage"}
    for b in BOSSES:
        a = EN.ARCHETYPES[b]
        assert a["boss"] and a["gold"] == 0 and 500 <= a["hp"] <= 800
        assert b in EN.RELIC_OF


# ---------------------------------------------------------------- rosters
def test_roster_shape_and_elites():
    for seed in range(40):
        for floor in (1, 2):
            for elite in (False, True):
                waves = EN.room_roster(floor, 1, elite, random.Random(seed))
                assert 1 <= len(waves) <= 2
                for wave in waves:
                    assert 2 <= len(wave) <= 3
                    assert len({k for k, _, _ in wave}) == len(wave)     # mixed roles
                    assert len({a for _, a, _ in wave}) >= 2
                assert sum(el for wave in waves for _, _, el in wave) == (1 if elite else 0)
                kinds = {k for wave in waves for k, _, _ in wave}
                assert kinds <= set(EN.ORDINARY[floor])
    f1 = sum(len(w) for w in EN.room_roster(1, 0, False, random.Random(0)))
    f2 = sum(len(w) for w in EN.room_roster(2, 0, False, random.Random(0)))
    assert f2 > f1


def test_roster_is_seeded():
    a = EN.room_roster(2, 5, True, random.Random(42))
    b = EN.room_roster(2, 5, True, random.Random(42))
    assert a == b


def test_ordinary_enemy_stats_in_range():
    for k in ("brute", "caster", "skirmisher", "sentinel"):
        a = EN.ARCHETYPES[k]
        assert 90 <= a["hp"] <= 150 and a["fragment"]
    e = EN.make_enemy("brute", Element.ROCK, random.Random(0), elite=True)
    assert e.elite and e.fragment and e.name.startswith("Elite") and e.hp > 130


def test_spawns_respect_min_distance_in_rooms():
    from prototype.expedition import Run
    for seed in range(8):
        r = Run(Covenant.KHAROS, default_loadout(Covenant.KHAROS), seed=seed)
        for _ in range(int(1.0 / DT)):
            r.update(DT, InputState())
        p = r.world.player
        assert r.world.enemies
        for e in r.world.enemies:
            assert math.hypot(e.x - p.x, e.y - p.y) >= C.SPAWN_MIN_DIST - 1e-6


# ---------------------------------------------------------------- navigation
@pytest.mark.parametrize("kind", ["brute", "skirmisher", "caster", "champion"])
def test_enemy_navigates_around_blocking_pillar(kind):
    w = make_world(seed=1)
    w.layout.pillars = [Rect(288, 120, 32, 140)]       # tall pillar between them
    w.player.x, w.player.y = 230, 190
    w.player.hp = 1e9
    e = w.spawn_enemy(kind, Element.ROCK, 380, 190)
    e.spawn_timer = 0
    assert not w.los(e.x, e.y, w.player.x, w.player.y)
    reached = [None]

    def check(w):
        if reached[0] is None and w.los(e.x, e.y, w.player.x, w.player.y):
            reached[0] = w.time
    run(w, 6.0, each=check)
    assert reached[0] is not None and reached[0] < 5.0, kind


def test_ranged_attackers_hold_fire_without_line_of_sight():
    w = make_world(seed=1)
    w.layout.pillars = [Rect(288, 40, 32, 300)]        # wall-like pillar, no way around
    w.player.x, w.player.y = 200, 190
    w.player.hp = 1e9
    e = w.spawn_enemy("caster", Element.ROCK, 420, 190)
    e.spawn_timer = 0
    run(w, 10.0)
    assert not any(b.hostile for b in w.bolts)
    assert w.stats["damage_taken"] == 0
