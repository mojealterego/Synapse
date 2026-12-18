from copy import deepcopy

import pytest

from synapse_server.errors import ValidationFailure
from synapse_server.rules_engine import (
    add_event, create_initial_state, evaluate_scenario, run_cycle,
    trigger_matches, validate_rule_payload,
)


def host():
    return {"id": "host-id", "display_name": "Host", "role": "HOST"}


def rule(rule_id=1, **overrides):
    value = {
        "id": rule_id, "name": f"Rule {rule_id}", "trigger": "ALWAYS",
        "effect": "BOOST_TARGET", "threshold": 60, "magnitude": 5,
        "priority": 2, "cooldown": 0, "last_fired_cycle": None,
        "active": True, "author_id": "host-id", "author": "Host",
    }
    value.update(overrides)
    return value


def test_cycle_is_deterministic_and_does_not_mutate_input():
    initial = create_initial_state("HARMONY", host())
    initial["rules"] = [rule(1), rule(2, effect="TRANSFER_NEXT")]
    before = deepcopy(initial)
    first, first_meta = run_cycle(initial)
    second, second_meta = run_cycle(initial)
    assert first == second
    assert first_meta == second_meta
    assert initial == before


def test_priority_conflict_is_deterministic_and_explained():
    initial = create_initial_state("HARMONY", host())
    initial["rules"] = [rule(4, priority=2), rule(3, priority=5)]
    updated, meta = run_cycle(initial)
    assert meta["fired"] == 1
    assert meta["suppressed"] == 1
    assert any(event["kind"] == "CONFLICT" for event in updated["events"])
    assert updated["rules"][0]["last_fired_cycle"] is None
    assert updated["rules"][1]["last_fired_cycle"] == 1


def test_cooldown_skips_exactly_the_configured_intervening_cycle():
    state = create_initial_state("HARMONY", host())
    state["rules"] = [rule(1, cooldown=1)]
    first, meta1 = run_cycle(state)
    second, meta2 = run_cycle(first)
    third, meta3 = run_cycle(second)
    assert [meta1["fired"], meta2["fired"], meta3["fired"]] == [1, 0, 1]


def test_energy_never_leaves_zero_to_one_hundred():
    state = create_initial_state("HARMONY", host())
    state["rules"] = [rule(1, effect="SPREAD", magnitude=30), rule(2, effect="INVERT_SOURCE", priority=4)]
    for _ in range(120):
        if state["game_status"] != "ACTIVE":
            state["game_status"] = "ACTIVE"
            state["total_cycles"] = 0
        state, _ = run_cycle(state)
    assert all(0 <= node["energy"] <= 100 for node in state["nodes"])


def test_rule_payload_rejects_unknown_fields_and_boolean_integers():
    with pytest.raises(ValidationFailure):
        validate_rule_payload({"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "is_admin": True}, host(), 1)
    with pytest.raises(ValidationFailure):
        validate_rule_payload({"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "magnitude": True}, host(), 1)


def test_rule_payload_rejects_out_of_range_values_and_bad_names():
    for payload in (
        {"name": "", "trigger": "ALWAYS", "effect": "SPREAD"},
        {"name": "x" * 49, "trigger": "ALWAYS", "effect": "SPREAD"},
        {"name": "x", "trigger": "UNKNOWN", "effect": "SPREAD"},
        {"name": "x", "trigger": "ALWAYS", "effect": "UNKNOWN"},
        {"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "threshold": -1},
        {"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "magnitude": 31},
        {"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "priority": 6},
        {"name": "x", "trigger": "ALWAYS", "effect": "SPREAD", "cooldown": 9},
    ):
        with pytest.raises(ValidationFailure):
            validate_rule_payload(payload, host(), 1)


def test_each_effect_executes_and_clamps_energy():
    effects = ["BOOST_TARGET", "TRANSFER_NEXT", "DRAIN_SOURCE", "INVERT_SOURCE", "RESTORE_MEMORY", "SPREAD"]
    for index, effect in enumerate(effects, start=1):
        state = create_initial_state("HARMONY", host())
        state["rules"] = [rule(index, effect=effect, magnitude=30)]
        updated, meta = run_cycle(state)
        assert meta["fired"] == 1
        assert all(0 <= node["energy"] <= 100 for node in updated["nodes"])
        assert updated["rules"][0]["last_fired_cycle"] == 1


def test_all_trigger_branches_are_handled():
    state = create_initial_state("HARMONY", host())
    assert trigger_matches({"trigger": "ALWAYS"}, state)
    assert trigger_matches({"trigger": "ENERGY_ABOVE", "threshold": 0}, state)
    assert trigger_matches({"trigger": "ENERGY_BELOW", "threshold": 100}, state)
    assert not trigger_matches({"trigger": "NODE_CHANGED"}, state)
    state["last_changed_node"] = 2
    assert trigger_matches({"trigger": "NODE_CHANGED"}, state)
    assert not trigger_matches({"trigger": "UNSUPPORTED"}, state)


def test_harmony_and_surge_scenario_win():
    harmony = create_initial_state("HARMONY", host())
    for node in harmony["nodes"]:
        node["energy"] = 52
    assert evaluate_scenario(harmony)["won"]
    won, _ = run_cycle(harmony)
    assert won["game_status"] == "WON"

    surge = create_initial_state("SURGE", host())
    for node in surge["nodes"]:
        node["energy"] = 80
    assert evaluate_scenario(surge)["won"]


def test_survival_requires_eight_cycles_and_fails_after_limit():
    state = create_initial_state("SURVIVAL", host())
    state["total_cycles"] = 7
    assert not evaluate_scenario(state)["won"]
    state["total_cycles"] = 8
    for node in state["nodes"]:
        node["energy"] = 50
    assert evaluate_scenario(state)["won"]
    for node in state["nodes"]:
        node["energy"] = 5
    assert not evaluate_scenario(state)["won"]


def test_finished_scenario_cannot_advance_again():
    state = create_initial_state("HARMONY", host())
    for node in state["nodes"]:
        node["energy"] = 52
    won, _ = run_cycle(state)
    with pytest.raises(ValidationFailure):
        run_cycle(won)


def test_unknown_scenario_is_rejected():
    with pytest.raises(ValidationFailure):
        create_initial_state("UNKNOWN", host())


def test_event_history_and_detail_are_bounded():
    state = create_initial_state("HARMONY", host())
    for index in range(80):
        add_event(state, "SYSTEM", f"Event {index}", "x" * 600)
    assert len(state["events"]) == 50
    assert len(state["events"][0]["detail"]) == 500


def test_rule_payload_accepts_explicit_node_targets_and_rejects_invalid_ids():
    configured = validate_rule_payload(
        {
            "name": "Directed transfer",
            "trigger": "ALWAYS",
            "effect": "TRANSFER_NEXT",
            "source_node_id": 1,
            "target_node_id": 5,
        },
        host(),
        1,
    )
    assert configured["source_node_id"] == 1
    assert configured["target_node_id"] == 5

    for source, target in ((True, 2), (0, 2), (9, 2), (1, 99), (1, 1)):
        with pytest.raises(ValidationFailure):
            validate_rule_payload(
                {
                    "name": "Invalid transfer",
                    "trigger": "ALWAYS",
                    "effect": "TRANSFER_NEXT",
                    "source_node_id": source,
                    "target_node_id": target,
                },
                host(),
                1,
            )


def test_explicit_node_targets_override_automatic_mapping():
    state = create_initial_state("HARMONY", host())
    before = {node["id"]: node["energy"] for node in state["nodes"]}
    state["rules"] = [
        rule(1, effect="TRANSFER_NEXT", magnitude=7, source_node_id=1, target_node_id=5)
    ]

    updated, metadata = run_cycle(state)

    after = {node["id"]: node["energy"] for node in updated["nodes"]}
    assert metadata["fired"] == 1
    assert after[1] == before[1] - 7
    assert after[5] == before[5] + 7


def test_rules_targeting_different_nodes_do_not_suppress_each_other():
    state = create_initial_state("HARMONY", host())
    before = {node["id"]: node["energy"] for node in state["nodes"]}
    state["rules"] = [
        rule(1, effect="BOOST_TARGET", magnitude=5, target_node_id=1),
        rule(2, effect="BOOST_TARGET", magnitude=8, target_node_id=5),
    ]

    updated, metadata = run_cycle(state)

    after = {node["id"]: node["energy"] for node in updated["nodes"]}
    assert metadata["fired"] == 2
    assert metadata["suppressed"] == 0
    assert after[1] == before[1] + 5
    assert after[5] == before[5] + 8


def test_transfer_with_explicit_target_avoids_automatic_source_collision():
    state = create_initial_state("HARMONY", host())
    before = {node["id"]: node["energy"] for node in state["nodes"]}
    state["rules"] = [
        rule(1, effect="TRANSFER_NEXT", magnitude=6, target_node_id=3)
    ]

    updated, metadata = run_cycle(state)

    after = {node["id"]: node["energy"] for node in updated["nodes"]}
    assert metadata["fired"] == 1
    assert after[3] == before[3] + 6
    assert after[4] == before[4] - 6
