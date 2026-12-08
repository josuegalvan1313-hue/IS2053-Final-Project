# Prototype 0.2 — test results

Recorded by Claude on 2026-12-05 in the Claude Code cloud container (Linux, headless,
SDL dummy video driver). These are the actual commands and outputs of this session.
**No human playtest of 0.2 was performed.** Nothing was run on Windows or with a real window,
mouse or display scaling. The 0.1 results remain on `feature/roguelite-prototype`.

## Environment

```text
Python 3.12.3
pygame 2.6.1 SDL (2, 28, 4)
pytest 9.2.0
Linux 6.18.44-fc-v1252
```

Commands were run from the repository root using a Python 3.12 venv with
`pip install -r prototype/requirements.txt`. They were run on the code committed together with
this file.

## 1. Static checks

```bash
python -m compileall -q prototype
python -m pyflakes prototype
```

Result: no errors, no warnings.

## 2. Automated suite

```bash
python -m pytest prototype/tests -v -p no:cacheprovider
```

Result: **229 passed in 25.62 s**, 0 failed, 0 skipped.

| File | Passed | Scope |
|---|---|---|
| test_rules.py | 41 | matrix (9 outcomes), absolute immunity, openings, mixed/dual split, layered wards (R-01, R-02), viability (exhaustive per covenant), covenant restrictions, relics Unblessed-only, milestone-only ranks, no favor/action counters, rewards |
| test_world.py | 32 | movement/dash/walls, rejection penalty once per activation, no penalty when anything was damaged / mixed partial, delayed-glyph penalty, bounded amount, no lockout, openings at contact time, guard before opening, buffering and expiry, same-slot stages, cross-slot chain + windup + finisher, rejection/timeout/dash end chains, resonance, all fusion cases with donor elements and no recursion, parry, reflect, hitstun, pillars block strikes (R-04), staggered foes cannot guard |
| test_economy.py | 14 | seeded covenant-compatible offers, buy/replace/stash, insufficient gold, viability and covenant refusals, leaving without buying, forge attune/dual/modify with preview and cost, dual-damage preview, Unblessed fragment infusion, relic claims atomic/once/Unblessed-only/no item loss |
| test_expedition.py | 14 | plan structure, full expedition victory for every covenant, ranks granted exactly at milestones, actions never change rank, relic inspect/leave/claim and use in the next floor, blessed bosses leave no relic, elite fragment vs gold, hub overlays leavable, gold reset on restart, defeat/restart reset, reward softlock, sanctuary rest, door grace and relic warning |
| test_enemies.py | 70 | telegraphs >= 0.4 s for every archetype/boss pattern, passive player is damaged, no attacks while spawning, openings only in declared windows, breakthrough, Skirmisher/Sentinel guard vs rejection, Champion guard/parry/counter, anti-repeat, boss phases, Archmage summon cap and dispel, bosses damageable by every default loadout, pillar navigation, rosters, spawn distance |
| test_covenants.py | 34 | rank 0/1/2 add new interactions for Kharos/Veyra/Syth, Resolve caps and release, counter window, fortified transforms, anchor cap/detonation/ley line/echo bounds, Flow window/step/finisher, rank never changed by actions, Unblessed inert, reset_transient |
| test_app.py | 24 | menu flow for all four covenants, pause, loadout restriction, mouse<->world mapping at 1280x720 / 1920x1080 / 1000x700 letterbox with and without shake (R-05), buffered press on short frames (R-03), every overlay draws and closes, shop purchase by mouse, forge op by keyboard, restart, python -m prototype launches |

Per-test results:

```text
test_app.py::test_menu_flow_for_every_covenant[0] PASSED
test_app.py::test_menu_flow_for_every_covenant[1] PASSED
test_app.py::test_menu_flow_for_every_covenant[2] PASSED
test_app.py::test_menu_flow_for_every_covenant[3] PASSED
test_app.py::test_loadout_only_offers_covenant_items PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake0-size0] PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake0-size1] PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake0-size2] PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake1-size0] PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake1-size1] PASSED
test_app.py::test_mouse_to_world_matches_what_is_drawn[shake1-size2] PASSED
test_app.py::test_ui_hit_testing_uses_the_same_transform PASSED
test_app.py::test_press_on_short_frame_is_not_lost PASSED
test_app.py::test_every_overlay_draws_and_closes[reward] PASSED
test_app.py::test_every_overlay_draws_and_closes[rank_up] PASSED
test_app.py::test_every_overlay_draws_and_closes[shop] PASSED
test_app.py::test_every_overlay_draws_and_closes[forge] PASSED
test_app.py::test_every_overlay_draws_and_closes[relic] PASSED
test_app.py::test_shop_purchase_by_mouse PASSED
test_app.py::test_forge_apply_by_keyboard PASSED
test_app.py::test_results_and_restart_reset_the_run PASSED
test_app.py::test_feedback_events_produce_particles_and_never_crash PASSED
test_app.py::test_entry_point_headless PASSED
test_app.py::test_entry_point_autoplay_with_covenant PASSED
test_covenants.py::test_make_runtime_dispatch PASSED
test_covenants.py::test_unblessed_runtime_is_inert PASSED
test_covenants.py::test_kharos_resolve_needs_block_then_melee_hit PASSED
test_covenants.py::test_kharos_resolve_is_capped_across_wards PASSED
test_covenants.py::test_kharos_counter_window_only_from_rank_1 PASSED
test_covenants.py::test_kharos_counter_window_expires PASSED
test_covenants.py::test_kharos_rank2_fortified_release_transforms_enhanced_slot PASSED
test_covenants.py::test_kharos_rank2_fortified_ward_strikes_back_on_blocks PASSED
test_covenants.py::test_veyra_spells_leave_capped_anchors PASSED
test_covenants.py::test_veyra_different_ability_detonates_anchor PASSED
test_covenants.py::test_veyra_same_slot_does_not_detonate PASSED
test_covenants.py::test_veyra_link_only_from_rank_1_and_bounded PASSED
test_covenants.py::test_veyra_ley_line_damages_crossing_foe_with_interval PASSED
test_covenants.py::test_veyra_rank2_echo_consumes_anchors PASSED
test_covenants.py::test_veyra_echo_does_not_create_anchors_or_recurse PASSED
test_covenants.py::test_syth_flow_after_dodge_skips_windup_and_starts_follow_up PASSED
test_covenants.py::test_syth_flow_after_parry_and_expiry PASSED
test_covenants.py::test_syth_flow_step_keeps_chain_from_rank_1 PASSED
test_covenants.py::test_syth_finisher_after_two_chained_hits_only_at_rank_2 PASSED
test_covenants.py::test_syth_finisher_once_per_chain PASSED
test_covenants.py::test_each_rank_adds_a_new_interaction[Covenant.KHAROS] PASSED
test_covenants.py::test_each_rank_adds_a_new_interaction[Covenant.VEYRA] PASSED
test_covenants.py::test_each_rank_adds_a_new_interaction[Covenant.SYTH] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[0-Covenant.KHAROS] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[0-Covenant.VEYRA] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[0-Covenant.SYTH] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[0-Covenant.UNBLESSED] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[1-Covenant.KHAROS] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[1-Covenant.VEYRA] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[1-Covenant.SYTH] PASSED
test_covenants.py::test_favoured_actions_never_change_rank[1-Covenant.UNBLESSED] PASSED
test_covenants.py::test_resources_bounded_and_reset[Covenant.KHAROS] PASSED
test_covenants.py::test_resources_bounded_and_reset[Covenant.VEYRA] PASSED
test_covenants.py::test_resources_bounded_and_reset[Covenant.SYTH] PASSED
test_economy.py::test_offers_are_seeded_and_covenant_compatible PASSED
test_economy.py::test_buy_replaces_slot_moves_old_to_stash_and_charges_gold PASSED
test_economy.py::test_insufficient_gold_changes_nothing PASSED
test_economy.py::test_purchase_that_breaks_viability_is_refused PASSED
test_economy.py::test_covenant_restriction_enforced_at_purchase PASSED
test_economy.py::test_stash_limit_and_equip_from_stash PASSED
test_economy.py::test_leaving_without_buying_is_always_possible PASSED
test_economy.py::test_forge_attune_dual_modify_with_preview_and_cost PASSED
test_economy.py::test_forge_dual_damage_preview_splits PASSED
test_economy.py::test_forge_refuses_invalid_and_unaffordable_without_changes PASSED
test_economy.py::test_fragment_infusion_is_unblessed_only_and_consumes_the_fragment PASSED
test_economy.py::test_forge_options_report_problems_instead_of_hiding PASSED
test_economy.py::test_relic_claim_is_atomic_once_only_and_unblessed_only PASSED
test_economy.py::test_relic_claim_refused_when_it_would_lose_an_item_or_break_viability PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[brute] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[caster] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[skirmisher] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[sentinel] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[wisp] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[champion] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[colossus] PASSED
test_enemies.py::test_every_attack_is_telegraphed_first[archmage] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[brute] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[caster] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[skirmisher] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[sentinel] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[wisp] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[champion] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[colossus] PASSED
test_enemies.py::test_enemies_threaten_a_passive_player[archmage] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[brute] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[caster] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[skirmisher] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[sentinel] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[wisp] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[champion] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[colossus] PASSED
test_enemies.py::test_no_attacks_or_damage_while_spawning[archmage] PASSED
test_enemies.py::test_openings_only_in_defined_windows[brute] PASSED
test_enemies.py::test_openings_only_in_defined_windows[caster] PASSED
test_enemies.py::test_openings_only_in_defined_windows[skirmisher] PASSED
test_enemies.py::test_openings_only_in_defined_windows[sentinel] PASSED
test_enemies.py::test_openings_only_in_defined_windows[wisp] PASSED
test_enemies.py::test_openings_only_in_defined_windows[champion] PASSED
test_enemies.py::test_openings_only_in_defined_windows[colossus] PASSED
test_enemies.py::test_openings_only_in_defined_windows[archmage] PASSED
test_enemies.py::test_opening_lets_rejected_element_break_through PASSED
test_enemies.py::test_skirmisher_guard_blocks_front_not_back_and_no_penalty PASSED
test_enemies.py::test_champion_guards_melee_and_parries_magic_then_counters PASSED
test_enemies.py::test_champion_guard_drop_is_an_opening PASSED
test_enemies.py::test_player_parry_exposes_attacker PASSED
test_enemies.py::test_champion_pattern_anti_repeat PASSED
test_enemies.py::test_champion_long_fight_never_repeats_three_times PASSED
test_enemies.py::test_boss_phase_two_changes_behaviour[champion] PASSED
test_enemies.py::test_boss_phase_two_changes_behaviour[colossus] PASSED
test_enemies.py::test_boss_phase_two_changes_behaviour[archmage] PASSED
test_enemies.py::test_champion_phase_two_unlocks_dash_through PASSED
test_enemies.py::test_archmage_summons_never_exceed_two PASSED
test_enemies.py::test_summons_vanish_with_archmage PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.KHAROS-champion] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.KHAROS-colossus] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.KHAROS-archmage] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.VEYRA-champion] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.VEYRA-colossus] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.VEYRA-archmage] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.SYTH-champion] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.SYTH-colossus] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.SYTH-archmage] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.UNBLESSED-champion] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.UNBLESSED-colossus] PASSED
test_enemies.py::test_every_boss_damageable_by_default_loadouts[Covenant.UNBLESSED-archmage] PASSED
test_enemies.py::test_scripted_boss_kill_completes[champion] PASSED
test_enemies.py::test_scripted_boss_kill_completes[colossus] PASSED
test_enemies.py::test_scripted_boss_kill_completes[archmage] PASSED
test_enemies.py::test_boss_for_floor PASSED
test_enemies.py::test_roster_shape_and_elites PASSED
test_enemies.py::test_roster_is_seeded PASSED
test_enemies.py::test_ordinary_enemy_stats_in_range PASSED
test_enemies.py::test_spawns_respect_min_distance_in_rooms PASSED
test_enemies.py::test_enemy_navigates_around_blocking_pillar[brute] PASSED
test_enemies.py::test_enemy_navigates_around_blocking_pillar[skirmisher] PASSED
test_enemies.py::test_enemy_navigates_around_blocking_pillar[caster] PASSED
test_enemies.py::test_enemy_navigates_around_blocking_pillar[champion] PASSED
test_enemies.py::test_ranged_attackers_hold_fire_without_line_of_sight PASSED
test_expedition.py::test_plan_has_two_floors_hub_and_two_bosses PASSED
test_expedition.py::test_full_expedition_reaches_victory_for_every_covenant PASSED
test_expedition.py::test_milestones_grant_ranks_exactly_once_and_only_there PASSED
test_expedition.py::test_actions_alone_never_change_rank PASSED
test_expedition.py::test_unblessed_boss_relic_claim_and_use_in_next_room PASSED
test_expedition.py::test_blessed_boss_leaves_no_relic PASSED
test_expedition.py::test_elite_fragment_unblessed_gold_blessed PASSED
test_expedition.py::test_hub_shop_and_forge_overlays_can_be_left_without_buying PASSED
test_expedition.py::test_gold_earned_and_carried_and_reset_on_restart PASSED
test_expedition.py::test_defeat_then_restart_resets_everything PASSED
test_expedition.py::test_invalid_reward_choice_never_softlocks PASSED
test_expedition.py::test_start_items_are_not_aliased_to_the_build PASSED
test_expedition.py::test_sanctuary_rest_restores_health_once_per_arrival PASSED
test_expedition.py::test_door_needs_grace_and_warns_before_abandoning_a_relic PASSED
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.ROCK-1-Outcome.NORMAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.PAPER-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.SCISSORS-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.ROCK-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.PAPER-1-Outcome.NORMAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.SCISSORS-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.ROCK-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.PAPER-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.SCISSORS-1-Outcome.NORMAL] PASSED
test_rules.py::test_counter_and_rejected_elements PASSED
test_rules.py::test_immunity_is_absolute_outside_openings PASSED
test_rules.py::test_opening_breakthrough_is_partial_and_only_for_immune_components PASSED
test_rules.py::test_mixed_elements_split_then_sum PASSED
test_rules.py::test_dual_element_is_versatile_not_double PASSED
test_rules.py::test_duplicate_or_empty_elements_rejected PASSED
test_rules.py::test_single_layer_matrix PASSED
test_rules.py::test_simultaneous_allocation_is_order_independent PASSED
test_rules.py::test_layer_stops_immune_component_even_when_breaking PASSED
test_rules.py::test_two_layers_keep_their_own_affinities[Element.ROCK] PASSED
test_rules.py::test_two_layers_keep_their_own_affinities[Element.PAPER] PASSED
test_rules.py::test_two_layers_keep_their_own_affinities[Element.SCISSORS] PASSED
test_rules.py::test_layer_order_matters_and_is_explicit PASSED
test_rules.py::test_enhanced_slot_is_stronger_and_slower PASSED
test_rules.py::test_reject_penalty_is_bounded PASSED
test_rules.py::test_movesets_have_distinct_timing_and_shapes PASSED
test_rules.py::test_modifiers_change_behaviour PASSED
test_rules.py::test_default_loadouts_valid PASSED
test_rules.py::test_covenant_restrictions PASSED
test_rules.py::test_relics_only_for_the_unblessed PASSED
test_rules.py::test_catalog_respects_covenant_forms PASSED
test_rules.py::test_every_valid_loadout_can_damage_every_affinity PASSED
test_rules.py::test_dual_item_counts_both_elements_for_viability PASSED
test_rules.py::test_dual_wards_refused PASSED
test_rules.py::test_rank_advances_only_through_milestones_once_in_order PASSED
test_rules.py::test_build_has_no_favor_or_action_counters PASSED
test_rules.py::test_unblessed_never_gains_rank PASSED
test_rules.py::test_rank_texts_are_mechanical_not_percentages PASSED
test_rules.py::test_fusion_preview_covers_all_nine_pairs PASSED
test_rules.py::test_damage_preview_matches_resolution PASSED
test_rules.py::test_rewards_always_three_valid_and_first_offers_fusion PASSED
test_rules.py::test_invalid_reward_refused_without_mutation PASSED
test_world.py::test_diagonal_movement_is_normalised PASSED
test_world.py::test_walls_block_movement PASSED
test_world.py::test_dash_fast_with_cooldown_and_iframes PASSED
test_world.py::test_collider_and_hurtbox_independent PASSED
test_world.py::test_rejection_penalty_applied_once_per_activation PASSED
test_world.py::test_rejection_does_not_lock_movement_dash_or_other_slots PASSED
test_world.py::test_one_rejected_target_among_damaged_targets_gives_no_penalty PASSED
test_world.py::test_mixed_element_ability_partially_working_is_not_penalised PASSED
test_world.py::test_delayed_glyph_rejection_penalises_after_it_fires PASSED
test_world.py::test_penalty_amount_is_bounded_and_matches_rule PASSED
test_world.py::test_opening_lets_wrong_element_break_through_at_contact_time PASSED
test_world.py::test_opening_that_closed_before_contact_does_not_apply PASSED
test_world.py::test_guard_is_checked_before_openings_and_is_not_rejection PASSED
test_world.py::test_input_buffer_starts_action_when_allowed_and_expires PASSED
test_world.py::test_same_slot_chain_progresses_through_stages_then_needs_cooldown PASSED
test_world.py::test_cross_slot_chain_with_contact_shortens_windup_and_marks_finisher PASSED
test_world.py::test_rejection_ends_the_chain PASSED
test_world.py::test_chain_window_times_out_and_cap_holds PASSED
test_world.py::test_dash_cancels_recovery_and_ends_chain PASSED
test_world.py::test_cannot_start_another_attack_during_active_or_windup_without_window PASSED
test_world.py::test_resonance_cross_element_chain PASSED
test_world.py::test_defense_plus_defense_layers_keep_donor_affinity PASSED
test_world.py::test_defense_plus_melee_counter_uses_donor_element_once PASSED
test_world.py::test_defense_plus_ranged_reacts_on_block PASSED
test_world.py::test_offense_plus_ranged_rider_and_no_recursion PASSED
test_world.py::test_offense_plus_defense_guard_layer_during_commitment PASSED
test_world.py::test_parry_window_halves_loss_and_exposes_attacker PASSED
test_world.py::test_paper_ward_reflects_blocked_bolts PASSED
test_world.py::test_body_damage_interrupts_windup_and_ends_chain PASSED
test_world.py::test_strikes_do_not_pass_through_pillars PASSED
test_world.py::test_defeat_freezes_world PASSED
test_world.py::test_staggered_foe_cannot_guard PASSED
```

## 3. Headless launches

```bash
SDL_VIDEODRIVER=dummy python -m prototype --headless --frames 300
SDL_VIDEODRIVER=dummy python -m prototype --headless --autoplay --covenant <name> --seed 2 --frames 3000
```

```text
launch exit 0
autoplay kharos exit 0
autoplay veyra exit 0
autoplay syth exit 0
autoplay unblessed exit 0
```

## 4. Reproducible scripted expeditions (feasibility only)

```bash
python -m prototype.autoplay --seeds 10
```

This plays each covenant's default loadout on seeds 1–10 through the full expedition. Two floors,
six fights, the sanctuary (the bot visits the merchant), rewards, relics and ranks are all
included. It uses normal mechanics only, through the public input API. Rerunning gives identical
numbers.

```text
Kharos    victories 7/10  rooms [7, 7, 7, 7, 7, 7, 3, 7, 7, 3]  sim s [143, 122, 103, 136, 155, 135, 58, 116, 134, 53]  dmg taken [118, 108, 59, 105, 138, 114, 124, 74, 109, 108]  rank [2, 2, 2, 2, 2, 2, 0, 2, 2, 0]
Veyra     victories 10/10  rooms [7, 7, 7, 7, 7, 7, 7, 7, 7, 7]  sim s [102, 130, 97, 101, 137, 113, 122, 132, 92, 103]  dmg taken [0, 25, 47, 34, 30, 82, 20, 41, 28, 36]  rank [2, 2, 2, 2, 2, 2, 2, 2, 2, 2]
Syth      victories 3/10  rooms [3, 7, 7, 7, 7, 6, 3, 7, 6, 7]  sim s [63, 149, 146, 140, 194, 123, 77, 183, 161, 157]  dmg taken [117, 176, 112, 198, 149, 188, 121, 190, 185, 178]  rank [0, 2, 2, 2, 2, 1, 0, 2, 1, 2]
Unblessed victories 10/10  rooms [7, 7, 7, 7, 7, 7, 7, 7, 7, 7]  sim s [107, 128, 134, 122, 118, 126, 135, 124, 124, 131]  dmg taken [55, 59, 58, 79, 54, 16, 56, 13, 39, 14]  relics [1, 1, 1, 1, 1, 1, 1, 1, 1, 1]
```

`rooms` is the room reached (7 = the final boss room), `sim s` is simulated seconds, and
`rank`/`relics` are the covenant rank reached or the relics claimed.

**What this shows**
- No softlocks or stalls: all 40 runs ended in victory or defeat.
- Ranks were granted only at milestones: rank 2 is reached exactly when the run gets past
  room 6.
- The Unblessed claimed a boss relic in 10/10 runs and used it on floor 2.

**What it does not show**
- Fun, human difficulty or human run length. The pilot reacts perfectly to telegraphs, plays
  melee crudely, does not use chains on purpose, and ignores covenant mechanics.
- In particular, the lower win rate of the melee covenants (Kharos 7/10, Syth 3/10) with this
  pilot is not a human balance measurement (review R-08).

**Problems the scripted runs found and fixed during integration**
- A Sentinel stall: the bot never flanked. The bot was fixed, and the game rule "staggered foes
  cannot guard" was added.
- Abandoned relics: a player standing at the door when the boss died left the room instantly.
  The door now has a 0.6 s grace period and a depth threshold, and the first attempt to leave an
  unclaimed relic only warns.
- No recovery between floors: the sanctuary rest (+50% max HP) was added.

## 5. Visual check

Headless screenshots at 1280x720 were taken by the UI subagent and reviewed by Claude: title,
covenant select, loadout, combat with the target panel and chain indicator, F3 debug, reward,
rank-up, hub, shop, forge, relic, pause and results. Menu and HUD text renders at native
resolution and is sharp. The screenshots are not committed.

## 6. Baseline untouched

```bash
git diff HEAD -- final_project | wc -l
```

Result: `0`.

## Not tested

- A real window on Windows/macOS, a real mouse and keyboard, DPI and resize behaviour on a
  desktop, and audio playback (only generation and silent fallback were exercised).
- Human playtesting: feel, readability under pressure, difficulty, run length (target 3–8 min),
  and whether the covenant ranks feel transformative in play.
- Python versions other than 3.12.3, and pygame versions other than 2.6.1.
