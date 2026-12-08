"""Core simulation: movement, rejection penalties, openings, chains/buffering,
fusion attribution, wards, enemies-to-player pipeline. Uses the 'dummy'
training enemy so results do not depend on enemy AI tuning."""
import math
import random

import pytest

from prototype import config as C
from prototype.rules import Build, Covenant, Element, Form, Item, default_loadout, reject_penalty
from prototype.world import InputState, World, make_layout

ROCK, PAPER, SCISSORS = Element.ROCK, Element.PAPER, Element.SCISSORS
DT = C.SIM_DT


def make_world(cov=Covenant.UNBLESSED, items=None, seed=3):
    b = Build.new(cov, items or default_loadout(cov))
    w = World(b, random.Random(seed), make_layout(random.Random(seed), 0, "hub"))
    w.player.x, w.player.y = 200, 190
    return w


def dummy(w, aff, dx=22, dy=0, hp=500):
    e = w.spawn_enemy("dummy", aff, w.player.x + dx, w.player.y + dy)
    e.spawn_timer = 0
    e.hp = e.max_hp = hp
    return e


def step(w, seconds, inp=None, aim=None):
    for _ in range(int(round(seconds / DT))):
        w.update(DT, inp or InputState(aim=aim or w.player.aim))


def press(w, slot, aim):
    p = [False, False, False]
    p[slot] = True
    w.update(DT, InputState(aim=aim, press=tuple(p)))


def kinds(w):
    return [ev.kind for ev in w.events]


# ------------------------------------------------------------------ movement (kept)
def test_diagonal_movement_is_normalised():
    w = make_world()
    step(w, 0.5, InputState(move=(1.0, 1.0)))
    assert math.hypot(w.player.x - 200, w.player.y - 190) == pytest.approx(
        C.PLAYER_SPEED * 0.5, rel=0.03)


def test_walls_block_movement():
    w = make_world()
    step(w, 3.0, InputState(move=(-1.0, -1.0)))
    assert w.player.x >= C.WALL + w.player.collider - 0.01
    assert w.player.y >= C.HUD_H + w.player.collider - 0.01


def test_dash_fast_with_cooldown_and_iframes():
    w = make_world()
    w.update(DT, InputState(move=(1.0, 0.0), dash=True))
    assert w.player.iframes > 0
    step(w, C.DASH_TIME, InputState(move=(1.0, 0.0)))
    assert w.player.x - 200 > C.PLAYER_SPEED * C.DASH_TIME * 2
    assert w.player.dash_cd > 0
    assert w.hit_player(30, (ROCK,)) in ("dodged", "ignored") or w.player.iframes <= 0


def test_collider_and_hurtbox_independent():
    w = make_world()
    e = dummy(w, ROCK)
    assert w.player.collider != w.player.hurt and e.collider != e.hurt


# ------------------------------------------------------------------ rejection
def test_rejection_penalty_applied_once_per_activation():
    w = make_world()                               # slot 0 Rock Fists
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    step(w, 0.8, aim=(e.x, e.y))
    assert e.hp == e.max_hp
    assert kinds(w).count("rejected") == 1 and kinds(w).count("penalty") == 1
    slot = w.build.slots[0]
    assert slot.penalty_flash > 0
    # remaining cooldown = base - elapsed + bounded penalty
    assert slot.cooldown_left > 0
    assert w.stats["penalties"] == 1


def test_rejection_does_not_lock_movement_dash_or_other_slots():
    w = make_world()
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    step(w, 0.7, aim=(e.x, e.y))
    assert not w.build.slots[0].ready
    x0 = w.player.x
    w.update(DT, InputState(move=(0.0, 1.0), dash=True))
    assert w.player.dash_time > 0                  # dash still works
    step(w, 0.3, InputState(move=(0.0, 1.0)))
    assert w.player.y != 190 or w.player.x != x0
    assert w.can_start(1)                          # another slot is still usable


def test_one_rejected_target_among_damaged_targets_gives_no_penalty():
    """Multi-target activation: if any target is damaged there is no penalty."""
    items = [Item.base(Form.MELEE, ROCK), Item.base(Form.RANGED, SCISSORS),
             Item.base(Form.RANGED, PAPER)]
    w = make_world(items=items)
    w.build.slots[0].item = Item("melee_rock", (ROCK,))
    paper = dummy(w, PAPER, 20, -6)
    rock = dummy(w, ROCK, 20, 6)
    press(w, 0, (w.player.x + 20, w.player.y))
    step(w, 0.8)
    assert paper.hp == paper.max_hp and rock.hp < rock.max_hp
    assert "rejected" in kinds(w) and "penalty" not in kinds(w)


def test_mixed_element_ability_partially_working_is_not_penalised():
    w = make_world()
    w.build.slots[0].item = Item("melee_rock", (ROCK, SCISSORS))
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    step(w, 0.8, aim=(e.x, e.y))
    assert e.hp < e.max_hp and "penalty" not in kinds(w) and "rejected" not in kinds(w)


def test_delayed_glyph_rejection_penalises_after_it_fires():
    w = make_world()                               # slot 2 Paper Spell (glyph), enhanced
    e = dummy(w, SCISSORS, 60, 0)                  # Scissors rejects Paper
    press(w, 2, (e.x, e.y))
    step(w, 0.25, aim=(e.x, e.y))
    assert "penalty" not in kinds(w)               # glyph has not fired yet
    step(w, 0.8, aim=(e.x, e.y))
    assert kinds(w).count("rejected") == 1 and kinds(w).count("penalty") == 1


def test_penalty_amount_is_bounded_and_matches_rule():
    w = make_world()
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    ev = None
    for _ in range(200):
        w.update(DT, InputState(aim=(e.x, e.y)))
        ev = next((x for x in w.events if x.kind == "penalty"), None)
        if ev:
            break
    assert ev is not None and ev["seconds"] == pytest.approx(reject_penalty(w.build.slots[0]))


# ------------------------------------------------------------------ openings
def test_opening_lets_wrong_element_break_through_at_contact_time():
    w = make_world()
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    step(w, 0.12, aim=(e.x, e.y))                  # still in windup
    e.opening = 0.5                                # window opens before contact
    step(w, 0.4, aim=(e.x, e.y))
    st = w.build.slots[0].item.stage(0)
    assert e.max_hp - e.hp == pytest.approx(st["power"] * C.OPENING_RATIO)
    assert "rejected" not in kinds(w) and "penalty" not in kinds(w)
    assert w.stats["openings"] == 1


def test_opening_that_closed_before_contact_does_not_apply():
    w = make_world()
    e = dummy(w, PAPER)
    e.opening = 0.05
    press(w, 0, (e.x, e.y))
    step(w, 0.6, aim=(e.x, e.y))
    assert e.hp == e.max_hp and "rejected" in kinds(w)


def test_guard_is_checked_before_openings_and_is_not_rejection():
    w = make_world()
    e = dummy(w, PAPER)
    e.opening = 2.0

    class Guarding:
        def incoming(self, world, enemy, hit):
            return "guard"

        def __getattr__(self, name):
            return lambda *a, **k: None
    e.ai = Guarding()
    press(w, 0, (e.x, e.y))
    step(w, 0.8, aim=(e.x, e.y))
    assert e.hp == e.max_hp
    assert "guarded" in kinds(w) and "rejected" not in kinds(w) and "penalty" not in kinds(w)


# ------------------------------------------------------------------ chains / buffering
def test_input_buffer_starts_action_when_allowed_and_expires():
    w = make_world(Covenant.SYTH)                  # slot 0 Scissor Blade (3 stages)
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    assert w.player.action.stage_index == 0
    press(w, 0, (e.x, e.y))                        # pressed during windup -> buffered
    assert w.player.buffer is not None
    step(w, 0.5, aim=(e.x, e.y))
    assert w.stats["max_chain"] >= 2               # buffered follow-up executed
    w2 = make_world(Covenant.SYTH)
    w2.build.slots[1].cooldown_left = 5.0
    press(w2, 1, (300, 190))
    assert w2.player.action is None
    step(w2, C.INPUT_BUFFER + 0.05)
    assert w2.player.buffer is None                # expired, nothing queued forever


def test_same_slot_chain_progresses_through_stages_then_needs_cooldown():
    w = make_world(Covenant.SYTH)
    e = dummy(w, PAPER, hp=2000)
    stages = []
    for i in range(300):
        p = (i % 5 == 0, False, False)
        w.update(DT, InputState(aim=(e.x, e.y), press=p))
        a = w.player.action
        if a and (not stages or stages[-1][1] != a.act.id):
            stages.append((a.stage_index, a.act.id))
    seq = [s for s, _ in stages]
    assert seq[:3] == [0, 1, 2]
    assert w.stats["max_chain"] <= C.CHAIN_MAX


def test_cross_slot_chain_with_contact_shortens_windup_and_marks_finisher():
    w = make_world(Covenant.SYTH)                  # slot 2 Paper Cut (enhanced)
    e = dummy(w, ROCK, hp=2000)                    # Rock: Scissors rejected, Paper crits
    w.build.slots[0].item = Item("melee_rock", (ROCK,))
    press(w, 0, (e.x, e.y))
    step(w, 0.42, aim=(e.x, e.y))                  # into recovery past cancel point
    assert w.player.chain.contact and w.player.chain.window > 0
    press(w, 2, (e.x, e.y))
    a = w.player.action
    assert a.slot == 2 and a.chained and a.finisher
    base = w.build.slots[2].item.stage(0, True)["windup"]
    assert a.stage["windup"] == pytest.approx(base * C.CHAIN_CONTACT_WINDUP)


def test_rejection_ends_the_chain():
    w = make_world(Covenant.SYTH)
    e = dummy(w, ROCK)                             # Scissor Blade is rejected by Rock
    press(w, 0, (e.x, e.y))
    step(w, 0.3, aim=(e.x, e.y))
    assert w.player.chain.window == 0 and w.player.chain.next_stage == {}
    assert "rejected" in kinds(w)


def test_chain_window_times_out_and_cap_holds():
    w = make_world(Covenant.SYTH)
    e = dummy(w, PAPER, hp=5000)
    press(w, 0, (e.x, e.y))
    step(w, 1.5, aim=(e.x, e.y))
    assert w.player.chain.count == 0 and "chain_end" in kinds(w)


def test_dash_cancels_recovery_and_ends_chain():
    w = make_world(Covenant.SYTH)
    e = dummy(w, PAPER)
    press(w, 0, (e.x, e.y))
    step(w, 0.2, aim=(e.x, e.y))
    assert w.player.action and w.player.action.phase == "recovery"
    w.update(DT, InputState(move=(0.0, 1.0), dash=True))
    assert w.player.action is None and w.player.dash_time > 0 and w.player.chain.count == 0


def test_cannot_start_another_attack_during_active_or_windup_without_window():
    w = make_world()
    press(w, 0, (300, 190))
    assert not w.can_start(1)                      # committed during windup


def test_resonance_cross_element_chain():
    w = make_world(Covenant.KHAROS)                # Rock Fists (0), Paper Cut (1)
    e = dummy(w, ROCK, hp=2000)
    press(w, 0, (e.x, e.y))
    step(w, 0.42, aim=(e.x, e.y))
    press(w, 1, (e.x, e.y))
    step(w, 0.5, aim=(e.x, e.y))
    assert w.stats["resonances"] == 1 and "resonance" in kinds(w)


# ------------------------------------------------------------------ fusion
def test_defense_plus_defense_layers_keep_donor_affinity():
    w = make_world(Covenant.KHAROS)
    w.build.slots[0].item = Item.base(Form.DEFENSE, PAPER)
    w.build.slots[2].fusion_donors.add(0)
    press(w, 2, (300, 190))
    step(w, 0.1)
    affs = [(l.affinity, l.source) for l in w.player.wards]
    assert affs == [(ROCK, "primary"), (PAPER, "donor")]
    assert w.hit_player(20, (SCISSORS,)) == "blocked"          # Rock layer rejects Scissors
    hp = w.player.hp
    w.hit_player(60, (PAPER,))                                  # crits Rock layer, Paper inner
    assert w.player.hp == pytest.approx(hp - 20)


def test_defense_plus_melee_counter_uses_donor_element_once():
    w = make_world(Covenant.KHAROS)                # donor slot 1 = Paper Cut
    w.build.slots[2].fusion_donors.add(1)
    e = dummy(w, ROCK, 24, 0)
    press(w, 2, (e.x, e.y))
    step(w, 0.1, aim=(e.x, e.y))
    w.hit_player(10, (ROCK,), source=e)
    w.hit_player(10, (ROCK,), source=e)
    assert kinds(w).count("fusion_counter") == 1
    step(w, 0.3, aim=(e.x, e.y))
    hit = next(ev for ev in w.events if ev.kind == "hit")
    assert hit["result"].components[0].element is PAPER and hit["secondary"]
    assert w.build.slots[1].ready                  # donor cooldown untouched


def test_defense_plus_ranged_reacts_on_block():
    items = [Item.base(Form.RANGED, PAPER), Item.base(Form.MELEE, SCISSORS),
             Item.base(Form.DEFENSE, ROCK)]
    w = make_world(Covenant.UNBLESSED, items)
    w.build.slots[2].fusion_donors.add(0)
    press(w, 2, (300, 190))
    step(w, 0.1)
    assert not w.glyphs and not w.bolts            # nothing fired on activation
    e = dummy(w, ROCK, 80, 0)
    w.hit_player(10, (ROCK,), source=e)
    assert w.glyphs and w.glyphs[0].elements == (PAPER,)


def test_offense_plus_ranged_rider_and_no_recursion():
    items = [Item.base(Form.RANGED, ROCK), Item.base(Form.RANGED, SCISSORS),
             Item.base(Form.RANGED, PAPER)]
    w = make_world(Covenant.VEYRA, items)
    w.build.slots[2].item = Item.base(Form.RANGED, SCISSORS)
    w.build.slots[2].fusion_donors.update({0})
    press(w, 2, (600, 190))
    step(w, 0.2, aim=(600, 190))
    assert len(w.bolts) == 2
    assert {b.elements for b in w.bolts} == {(SCISSORS,), (ROCK,)}
    assert sum(b.secondary for b in w.bolts) == 1
    assert w.build.slots[0].ready
    step(w, 3.0, aim=(600, 190))
    assert not w.bolts


def test_offense_plus_defense_guard_layer_during_commitment():
    w = make_world(Covenant.KHAROS)
    w.build.slots[2].item = Item.base(Form.MELEE, ROCK)
    w.build.slots[1].item = Item.base(Form.DEFENSE, SCISSORS)
    w.build.slots[2].fusion_donors.add(1)
    press(w, 2, (300, 190))
    assert w.player.wards and w.player.wards[0].source == "guard"
    assert w.player.wards[0].affinity is SCISSORS


# ------------------------------------------------------------------ wards / parry / reflect
def test_parry_window_halves_loss_and_exposes_attacker():
    w = make_world(Covenant.SYTH)                  # slot 1 Scissor Parry
    e = dummy(w, PAPER, 30, 0)
    press(w, 1, (e.x, e.y))
    step(w, 0.05)
    full = w.player.wards[0].durability
    assert w.hit_player(10, (SCISSORS,), source=e) == "parried"
    assert w.player.wards[0].durability == pytest.approx(full - 5)
    assert e.opening > 0
    assert w.hit_player(10, (SCISSORS,), source=e) == "blocked"     # one parry per window


def test_paper_ward_reflects_blocked_bolts():
    items = [Item.base(Form.MELEE, ROCK), Item.base(Form.RANGED, SCISSORS),
             Item.base(Form.DEFENSE, PAPER)]
    w = make_world(Covenant.UNBLESSED, items)
    e = dummy(w, ROCK, 120, 0)
    press(w, 2, (e.x, e.y))
    step(w, 0.1)
    b = w.enemy_bolt(e, math.pi, 200, 4, 8, x=w.player.x + 20, y=w.player.y)
    step(w, 0.2)
    assert b.reflected and not b.hostile and b.elements == (PAPER,)


def test_body_damage_interrupts_windup_and_ends_chain():
    w = make_world()
    press(w, 0, (300, 190))
    assert w.player.action.phase == "windup"
    w.hit_player(10, (ROCK,))
    assert w.player.action is None and w.player.hitstun > 0


def test_strikes_do_not_pass_through_pillars():
    w = make_world()
    from prototype.world import Rect
    w.layout.pillars.append(Rect(208, 170, 6, 40))
    e = dummy(w, SCISSORS, 25, 0)                  # Rock crits Scissors, but a pillar is between
    press(w, 0, (e.x, e.y))
    step(w, 0.6, aim=(e.x, e.y))
    assert e.hp == e.max_hp


def test_defeat_freezes_world():
    w = make_world()
    w.hit_player(10_000, (ROCK,))
    assert w.defeated
    t = w.time
    step(w, 0.5)
    assert w.time == t


def test_staggered_foe_cannot_guard():
    w = make_world()
    e = dummy(w, SCISSORS)

    class Guarding:
        def incoming(self, world, enemy, hit):
            return "guard"

        def __getattr__(self, name):
            return lambda *a, **k: None
    e.ai = Guarding()
    assert w.strike_enemy(e, 10, (ROCK,), None) is None          # guarded
    e.stagger = 0.5
    res = w.strike_enemy(e, 10, (ROCK,), None)
    assert res is not None and res.total == 20
