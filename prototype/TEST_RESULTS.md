# Prototype 0.1 — test results

Recorded by Claude on 2026-12-05 in the Claude Code cloud container (Linux, headless).
These are the actual commands and outputs from this session. **No human playtest was done.**
Nothing here was run on Windows or with a real window, mouse or keyboard.

## Environment

```text
Python 3.12.3
pygame 2.6.1 SDL (2, 28, 4)
pytest 9.2.0
Linux 6.18.44-fc-v1252
```

A Python 3.12 virtual environment with `pip install -r prototype/requirements.txt` (pygame 2.6.1).
Commands were run from the repository root on the commit that adds this file (the code was not
changed after these runs).

## 1. Compile check

```bash
python -m compileall -q prototype
```

Result: no errors (`compileall OK`). `pyflakes prototype` also reported no issues.

## 2. Automated test suite

```bash
python -m pytest prototype/tests -v -p no:cacheprovider
```

Result: **76 passed in 20.54 s**, 0 failed, 0 skipped. The smoke tests use `SDL_VIDEODRIVER=dummy`.

ACCEPTANCE.md coverage:

| Acceptance item | Tests |
|---|---|
| Nine RPS outcomes, neutral body | `test_all_nine_outcomes[*]`, `test_player_body_is_neutral`, `test_each_affinity_immune_to_exactly_one_element` |
| Mixed elements | `test_mixed_elements_split_evenly_then_summed`, `test_mixed_element_damage_is_never_fully_immune` |
| Shields use the same matrix, overflow | `test_shield_*` (rules), `test_shield_blocks_by_matrix_and_favor_is_capped` |
| Independent cooldowns, enhanced slot | `test_cooldowns_are_independent`, `test_enhanced_slot_is_stronger_and_slower` |
| Fusion: defense+melee, no recursion, all 9 pairs | `test_enhanced_defense_plus_melee_counter_triggers_once`, `test_fusion_does_not_recurse_or_consume_donor_cooldown`, `test_all_nine_fusion_pairs_have_defined_behaviour[*]` |
| Blessing restrictions, completability | `test_blessing_restrictions`, `test_single_offensive_element_rejected`, `test_every_valid_loadout_can_damage_every_affinity` (exhaustive 729 x 4) |
| Favor / evolution / essence / forbidden | `test_favor_only_from_patron_sources_and_evolves_once`, `test_blessing_evolution_effects`, `test_unblessed_gets_essence_not_favor`, `test_forbidden_options_and_dual_affinity`, `test_unblessed_forbidden_flow`, `test_divine_and_forbidden_evolutions_obtainable_in_a_run` |
| Rewards valid, no softlock | `test_reward_generation_always_three_valid_cards`, `test_first_reward_screen_offers_fusion`, `test_reward_fallback_prevents_softlock`, `test_invalid_reward_rejected_without_mutation`, `test_invalid_reward_choice_does_not_softlock` |
| Movement, dash, walls, hitboxes | `test_diagonal_movement_is_normalised`, `test_walls_block_movement`, `test_dash_is_fast_and_has_cooldown`, `test_collider_and_hurtbox_are_independent`, `test_melee_hits_each_target_once_per_activation` |
| Safe spawns, telegraphs | `test_spawns_are_safe_and_telegraphed`, `test_no_contact_damage_from_overlap`, `test_enemy_attacks_are_telegraphed[*]` |
| Room transitions, guardian, victory | `test_room_transitions_rewards_guardian_and_victory`, `test_guardian_shifts_affinity_and_stays_damageable`, `test_scripted_pilot_completes_expedition[*]` |
| Defeat and restart reset | `test_defeat_and_restart_reset_temporary_state`, `test_defeat_freezes_simulation`, `test_reward_cards_by_mouse_and_results_restart` |
| App: menus, 4 pacts, pause, F3, quit, `python -m prototype` | `test_menu_flow_pause_debug_and_quit`, `test_invalid_loadout_cannot_start`, `test_autoplay_reaches_results_headless`, `test_module_entry_point_launches_and_exits` |

Per-test results:

```text
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.ROCK-1-Outcome.NORMAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.PAPER-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.ROCK-Element.SCISSORS-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.ROCK-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.PAPER-1-Outcome.NORMAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.PAPER-Element.SCISSORS-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.ROCK-0-Outcome.IMMUNE] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.PAPER-2-Outcome.CRITICAL] PASSED
test_rules.py::test_all_nine_outcomes[Element.SCISSORS-Element.SCISSORS-1-Outcome.NORMAL] PASSED
test_rules.py::test_each_affinity_immune_to_exactly_one_element PASSED
test_rules.py::test_player_body_is_neutral PASSED
test_rules.py::test_mixed_elements_split_evenly_then_summed PASSED
test_rules.py::test_mixed_element_damage_is_never_fully_immune PASSED
test_rules.py::test_duplicate_or_empty_elements_rejected PASSED
test_rules.py::test_shield_immune_component_costs_no_durability PASSED
test_rules.py::test_shield_normal_and_critical_consumption PASSED
test_rules.py::test_shield_overflow_policy PASSED
test_rules.py::test_shield_mixed_elements PASSED
test_rules.py::test_enhanced_slot_is_stronger_and_slower PASSED
test_rules.py::test_cooldowns_are_independent PASSED
test_rules.py::test_ability_catalog_has_nine_named_abilities PASSED
test_rules.py::test_default_loadouts_are_valid PASSED
test_rules.py::test_blessing_restrictions PASSED
test_rules.py::test_single_offensive_element_rejected PASSED
test_rules.py::test_every_valid_loadout_can_damage_every_affinity PASSED
test_rules.py::test_favor_only_from_patron_sources_and_evolves_once PASSED
test_rules.py::test_blessing_evolution_effects PASSED
test_rules.py::test_unblessed_gets_essence_not_favor PASSED
test_rules.py::test_forbidden_options_and_dual_affinity PASSED
test_rules.py::test_dual_affinity_refused_on_shields PASSED
test_rules.py::test_reward_generation_always_three_valid_cards PASSED
test_rules.py::test_first_reward_screen_offers_fusion PASSED
test_rules.py::test_reward_fallback_prevents_softlock PASSED
test_rules.py::test_invalid_reward_rejected_without_mutation PASSED
test_rules.py::test_fuse_reward_links_donor_once PASSED
test_smoke.py::test_menu_flow_pause_debug_and_quit PASSED
test_smoke.py::test_invalid_loadout_cannot_start PASSED
test_smoke.py::test_reward_cards_by_mouse_and_results_restart PASSED
test_smoke.py::test_autoplay_reaches_results_headless PASSED
test_smoke.py::test_module_entry_point_launches_and_exits PASSED
test_world.py::test_diagonal_movement_is_normalised PASSED
test_world.py::test_walls_block_movement PASSED
test_world.py::test_dash_is_fast_and_has_cooldown PASSED
test_world.py::test_collider_and_hurtbox_are_independent PASSED
test_world.py::test_spawns_are_safe_and_telegraphed PASSED
test_world.py::test_no_contact_damage_from_overlap PASSED
test_world.py::test_melee_hits_each_target_once_per_activation PASSED
test_world.py::test_immune_target_takes_no_damage_and_shows_feedback PASSED
test_world.py::test_projectile_damage_and_wall_stop PASSED
test_world.py::test_shield_blocks_by_matrix_and_favor_is_capped PASSED
test_world.py::test_dash_iframes_dodge_and_credit_once PASSED
test_world.py::test_enhanced_defense_plus_melee_counter_triggers_once PASSED
test_world.py::test_fusion_does_not_recurse_or_consume_donor_cooldown PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.MELEE-Form.MELEE] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.MELEE-Form.RANGED] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.MELEE-Form.DEFENSE] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.RANGED-Form.MELEE] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.RANGED-Form.RANGED] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.RANGED-Form.DEFENSE] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.DEFENSE-Form.MELEE] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.DEFENSE-Form.RANGED] PASSED
test_world.py::test_all_nine_fusion_pairs_have_defined_behaviour[Form.DEFENSE-Form.DEFENSE] PASSED
test_world.py::test_enemy_attacks_are_telegraphed[Element.ROCK] PASSED
test_world.py::test_enemy_attacks_are_telegraphed[Element.PAPER] PASSED
test_world.py::test_enemy_attacks_are_telegraphed[Element.SCISSORS] PASSED
test_world.py::test_guardian_shifts_affinity_and_stays_damageable PASSED
test_world.py::test_room_transitions_rewards_guardian_and_victory PASSED
test_world.py::test_invalid_reward_choice_does_not_softlock PASSED
test_world.py::test_unblessed_forbidden_flow PASSED
test_world.py::test_defeat_and_restart_reset_temporary_state PASSED
test_world.py::test_defeat_freezes_simulation PASSED
test_world.py::test_scripted_pilot_completes_expedition[Allegiance.ROCK] PASSED
test_world.py::test_scripted_pilot_completes_expedition[Allegiance.PAPER] PASSED
test_world.py::test_scripted_pilot_completes_expedition[Allegiance.SCISSORS] PASSED
test_world.py::test_scripted_pilot_completes_expedition[Allegiance.UNBLESSED] PASSED
test_world.py::test_divine_and_forbidden_evolutions_obtainable_in_a_run PASSED
```

## 3. Headless launch smoke tests

```bash
SDL_VIDEODRIVER=dummy python -m prototype --headless --frames 300
SDL_VIDEODRIVER=dummy python -m prototype --headless --autoplay --seed 4 --frames 4000
```

Result: both exited with code 0.

## 4. Scripted-pilot batch (feasibility, not a playtest)

```bash
python -m prototype.autoplay --seeds 10
```

This plays each pact's default loadout on seeds 1–10 with the scripted pilot (normal mechanics,
always the first reward card), headless and without rendering:

```text
Rock      victories 10/10  evolved/forbidden 2/10  sim seconds [60, 51, 46, 57, 59, 63, 51, 62, 55, 61]  damage taken [0, 0, 12, 0, 10, 0, 0, 0, 0, 0]
Paper     victories 10/10  evolved/forbidden 10/10  sim seconds [57, 47, 52, 46, 57, 62, 52, 60, 58, 56]  damage taken [10, 0, 0, 0, 10, 0, 0, 0, 0, 0]
Scissors  victories 10/10  evolved/forbidden 10/10  sim seconds [41, 43, 40, 39, 44, 36, 44, 48, 45, 47]  damage taken [0, 16, 24, 0, 0, 0, 0, 0, 0, 12]
Unblessed victories 10/10  evolved/forbidden 10/10  sim seconds [63, 57, 61, 66, 73, 73, 64, 66, 67, 70]  damage taken [0, 0, 0, 0, 0, 0, 0, 0, 0, 10]
```

What this shows: every pact completed all 10 expeditions, with no softlocks or stalls. Veyra and
Syth evolved in 10/10 runs, and the Unblessed claimed forbidden power in 10/10.

What it does not show: human difficulty or run length. The pilot dodges every telegraph
perfectly, so it takes almost no damage, and its runs (36–73 simulated s) are much shorter than a
human's would be. Kharos evolved in only 2/10 bot runs because the pilot is rarely hit and so
rarely blocks. **Balance needs owner playtesting**, especially Kharos favor and the 3–8 minute
target.

## 5. Visual check

Headless screenshots of every scene (title, pact, loadout, combat, F3 overlay, reward cards,
guardian, results) were rendered and inspected by Claude during development. They are not
committed (placeholder art; no asset files).

## 6. Baseline untouched

```bash
git diff HEAD -- final_project | wc -l
```

Result: `0`. No changes to `final_project/`.

## Not tested

- A real window on Windows/macOS, real mouse/keyboard input, `SCALED` window sizing and DPI.
- Human playtesting, feel and balance.
- Python versions other than 3.12.3, and pygame versions other than 2.6.1.
