from copy import deepcopy

import pytest
from concurrent.futures import ThreadPoolExecutor

from synapse_server.errors import Conflict, Forbidden, Gone, Unauthorized, ValidationFailure
from synapse_server.service import OPERATOR_EFFECTS
from conftest import allowed_rule_payload


def test_create_and_join_keep_private_fragments_separate(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    assert "private_fragments" not in host["state"]
    assert "private_fragments" not in guest["state"]
    assert host["private_view"]["operator"] != guest["private_view"]["operator"]
    assert guest["private_view"] != host["private_view"]


def test_public_projection_never_contains_private_fragments(service):
    session = service.create_session("Host", "SURGE")
    snapshot = service.get_player_snapshot(session["session_id"], session["player_id"])
    assert "private_fragments" not in snapshot["state"]
    assert snapshot["private_view"] == session["private_view"]


def test_player_cannot_read_private_projection_of_another_player(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    state = service.repository.get_session_by_id(host["session_id"])["state"]
    with pytest.raises(Forbidden):
        service.project_state(state, "not-a-session-member")


def test_command_is_idempotent_and_reuses_original_response(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    payload = allowed_rule_payload(host)
    first, duplicate1 = service.command(
        session_id=host["session_id"], player=player, command_id="same-command-id-01",
        expected_version=host["version"], command_type="ADD_RULE", payload=payload,
    )
    second, duplicate2 = service.command(
        session_id=host["session_id"], player=player, command_id="same-command-id-01",
        expected_version=host["version"], command_type="ADD_RULE", payload=payload,
    )
    assert not duplicate1 and duplicate2
    assert first["version"] == second["version"]
    assert len(second["state"]["rules"]) == 1


def test_idempotency_key_cannot_be_reused_with_different_payload(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    payload = allowed_rule_payload(host)
    service.command(session_id=host["session_id"], player=player, command_id="reused-command-01",
                    expected_version=1, command_type="ADD_RULE", payload=payload)
    with pytest.raises(Conflict) as error:
        service.command(session_id=host["session_id"], player=player, command_id="reused-command-01",
                        expected_version=2, command_type="ADD_RULE", payload={**payload, "name": "changed"})
    assert error.value.details["idempotency_key_reused"] is True


def test_stale_command_version_returns_current_safe_projection(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    service.command(session_id=host["session_id"], player=player, command_id="version-command-01",
                    expected_version=1, command_type="ADD_NODE", payload={})
    with pytest.raises(Conflict) as error:
        service.command(session_id=host["session_id"], player=player, command_id="stale-command-01",
                        expected_version=1, command_type="ADD_NODE", payload={})
    details = error.value.details
    assert details["current_version"] == 2
    assert "private_fragments" not in details["state"]
    assert details["private_view"] == host["private_view"]


def test_operator_effect_allowlist_is_enforced_by_service(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    operator = host["private_view"]["operator"]
    forbidden_effect = next(effect for effect in {"BOOST_TARGET", "TRANSFER_NEXT", "DRAIN_SOURCE", "INVERT_SOURCE", "RESTORE_MEMORY", "SPREAD"} if effect not in OPERATOR_EFFECTS[operator])
    payload = {**allowed_rule_payload(host), "effect": forbidden_effect}
    if operator == "MEMORY":
        payload["trigger"] = "NODE_CHANGED"
    with pytest.raises(Forbidden):
        service.command(session_id=host["session_id"], player=player, command_id="operator-deny-01",
                        expected_version=1, command_type="ADD_RULE", payload=payload)


def test_host_can_transfer_ownership_atomically(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    host_player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    new_host_id = guest["player_id"]
    result, duplicate = service.command(
        session_id=host["session_id"], player=host_player, command_id="transfer-host-001",
        expected_version=guest["version"], command_type="TRANSFER_HOST", payload={"player_id": new_host_id},
    )
    assert not duplicate
    assert [player["role"] for player in result["state"]["players"]] == ["PLAYER", "HOST"]
    persisted = service.repository.get_session_by_id(host["session_id"])
    assert [player["role"] for player in persisted["state"]["players"]] == ["PLAYER", "HOST"]


def test_refresh_rotates_access_and_refresh_tokens(service):
    host = service.create_session("Host", "HARMONY")
    refreshed = service.refresh_session(host["session_id"], host["refresh_token"])
    assert refreshed["token"] != host["token"]
    assert refreshed["refresh_token"] != host["refresh_token"]
    with pytest.raises(Unauthorized):
        service.authenticate(host["session_id"], host["player_id"], host["token"])
    service.authenticate(host["session_id"], host["player_id"], refreshed["token"])
    with pytest.raises(Unauthorized):
        service.refresh_session(host["session_id"], host["refresh_token"])


def test_logout_revokes_access_and_refresh(service):
    host = service.create_session("Host", "HARMONY")
    service.logout(host["session_id"], host["player_id"])
    with pytest.raises(Unauthorized):
        service.authenticate(host["session_id"], host["player_id"], host["token"])
    with pytest.raises(Unauthorized):
        service.refresh_session(host["session_id"], host["refresh_token"])


def test_private_mission_progress_is_confined_to_each_player(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    state = service.repository.get_session_by_id(host["session_id"])["state"]
    private = state["private_fragments"][guest["player_id"]]
    private["mission"] = {"type": "NODE_ENERGY", "node_id": 1, "comparison": "AT_LEAST", "threshold": 50, "completed": False}
    for node in state["nodes"]:
        if node["id"] == 1:
            node["energy"] = 75
    service._update_private_missions(state)
    assert private["mission"]["completed"] is True
    assert private["personal_score"] == 1
    assert state["private_fragments"][host["player_id"]]["personal_score"] == 0


def test_reset_scenario_preserves_players_and_rotates_private_missions(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    result, _ = service.command(session_id=host["session_id"], player=player, command_id="reset-scenario-001",
                                expected_version=guest["version"], command_type="RESET_SCENARIO", payload={"scenario_id": "SURGE"})
    assert result["state"]["scenario_id"] == "SURGE"
    assert result["state"]["total_rules_created"] == 0
    assert len(result["state"]["players"]) == 2
    assert "private_fragments" not in result["state"]
    assert result["private_view"] == host["private_view"] or result["private_view"]["operator"] == host["private_view"]["operator"]


def test_only_host_can_add_nodes_and_close_room(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    player = {"id": guest["player_id"], "display_name": "Guest", "role": "PLAYER"}
    with pytest.raises(Forbidden):
        service.command(session_id=host["session_id"], player=player, command_id="player-add-node-01",
                        expected_version=guest["version"], command_type="ADD_NODE", payload={})
    with pytest.raises(Forbidden):
        service.command(session_id=host["session_id"], player=player, command_id="player-close-01",
                        expected_version=guest["version"], command_type="CLOSE_SESSION", payload={})


def test_finished_scenario_rejects_mutations_until_host_starts_rematch(service):
    host = service.create_session("Host", "HARMONY")
    session = service.repository.get_session_by_id(host["session_id"])
    session["state"]["game_status"] = "WON"
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(session["state"]), host["session_id"]),
        )
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    with pytest.raises(Gone):
        service.command(
            session_id=host["session_id"], player=player, command_id="after-win-0001",
            expected_version=1, command_type="ADD_NODE", payload={},
        )
    reset, duplicate = service.command(
        session_id=host["session_id"], player=player, command_id="after-win-reset-01",
        expected_version=1, command_type="RESET_SCENARIO", payload={"scenario_id": "SURGE"},
    )
    assert duplicate is False
    assert reset["state"]["game_status"] == "ACTIVE"
    assert reset["state"]["scenario_id"] == "SURGE"


def test_rule_service_rejects_nonexistent_target_nodes(service):
    host = service.create_session("Host", "HARMONY")
    stored = service.repository.get_session_by_id(host["session_id"])
    stored["state"]["private_fragments"][host["player_id"]]["operator"] = "FLOW"
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    with pytest.raises(ValidationFailure):
        service.command(
            session_id=host["session_id"],
            player=player,
            command_id="target-node-missing-01",
            expected_version=1,
            command_type="ADD_RULE",
            payload={
                "name": "Bad target",
                "trigger": "ALWAYS",
                "effect": "TRANSFER_NEXT",
                "source_node_id": 1,
                "target_node_id": 8,
            },
        )

def test_rule_service_rejects_same_transfer_source_and_target(service):
    host = service.create_session("Host", "HARMONY")
    stored = service.repository.get_session_by_id(host["session_id"])
    stored["state"]["private_fragments"][host["player_id"]]["operator"] = "FLOW"
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    with pytest.raises(ValidationFailure):
        service.command(
            session_id=host["session_id"],
            player=player,
            command_id="target-node-same-0001",
            expected_version=1,
            command_type="ADD_RULE",
            payload={
                "name": "No-op transfer",
                "trigger": "ALWAYS",
                "effect": "TRANSFER_NEXT",
                "source_node_id": 1,
                "target_node_id": 1,
            },
        )


def test_public_match_results_include_contributions_without_revealing_missions(service):
    host = service.create_session("Host", "HARMONY")
    stored = service.repository.get_session_by_id(host["session_id"])
    stored["state"]["nodes"] = [
        {**node, "energy": 52}
        for node in stored["state"]["nodes"]
    ]
    stored["state"]["private_fragments"][host["player_id"]]["mission"] = {
        "type": "NODE_ENERGY",
        "node_id": 1,
        "comparison": "AT_LEAST",
        "threshold": 50,
        "completed": False,
    }
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )

    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    result, duplicate = service.command(
        session_id=host["session_id"],
        player=player,
        command_id="score-final-win-0001",
        expected_version=1,
        command_type="RUN_CYCLE",
        payload={},
    )

    assert duplicate is False
    assert result["state"]["game_status"] == "WON"
    assert result["state"]["players"][0]["stats"]["cycles_advanced"] == 1
    assert result["state"]["results"] == [{
        "player_id": host["player_id"],
        "display_name": "Host",
        "score": 18,
        "rules_created": 0,
        "cycles_advanced": 1,
        "mission_bonus": 5,
        "team_victory_bonus": 10,
        "rank": 1,
    }]
    assert "private_fragments" not in result["state"]
    assert "mission" not in result["state"]["results"][0]
    assert result["private_view"]["mission"]["completed"] is True


def test_new_player_stats_are_initialized_and_reset_starts_fresh_match(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    assert host["state"]["players"][0]["stats"] == {
        "score": 0, "rules_created": 0, "cycles_advanced": 0,
    }
    assert guest["state"]["players"][1]["stats"] == {
        "score": 0, "rules_created": 0, "cycles_advanced": 0,
    }
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    result, duplicate = service.command(
        session_id=host["session_id"],
        player=player,
        command_id="score-reset-match-001",
        expected_version=guest["version"],
        command_type="RESET_SCENARIO",
        payload={"scenario_id": "SURGE"},
    )
    assert duplicate is False
    assert result["state"]["results"] is None
    assert all(p["stats"] == {"score": 0, "rules_created": 0, "cycles_advanced": 0} for p in result["state"]["players"])


def test_leave_session_removes_player_private_data_and_adjusts_turn(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    stored = service.repository.get_session_by_id(host["session_id"])
    stored["state"]["selected_player"] = 1
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )

    result = service.leave_session(host["session_id"], guest["player_id"])

    assert result["version"] == guest["version"] + 1
    assert [player["id"] for player in result["state"]["players"]] == [host["player_id"]]
    assert "private_fragments" not in result["state"]
    persisted = service.repository.get_session_by_id(host["session_id"])
    assert guest["player_id"] not in persisted["state"]["private_fragments"]
    assert result["state"]["selected_player"] == 0
    assert result["state"]["events"][0]["title"] == "Gracz opuścił pokój"
    with pytest.raises(Unauthorized):
        service.authenticate(host["session_id"], guest["player_id"], guest["token"])
    with pytest.raises(Unauthorized):
        service.refresh_session(host["session_id"], guest["refresh_token"])


def test_host_cannot_leave_while_other_players_remain(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    with pytest.raises(Forbidden):
        service.leave_session(host["session_id"], host["player_id"])
    current = service.repository.get_session_by_id(host["session_id"])
    assert [player["id"] for player in current["state"]["players"]] == [host["player_id"], guest["player_id"]]
    assert [player["role"] for player in current["state"]["players"]] == ["HOST", "PLAYER"]


def test_join_is_rejected_after_scenario_finishes(service):
    host = service.create_session("Host", "HARMONY")
    stored = service.repository.get_session_by_id(host["session_id"])
    stored["state"]["game_status"] = "WON"
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )
    with pytest.raises(Gone):
        service.join_session(host["room_code"], "LateGuest")


def test_closed_room_cannot_be_reopened_by_reset(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    closed, _ = service.command(
        session_id=host["session_id"], player=player, command_id="close-room-final-01",
        expected_version=1, command_type="CLOSE_SESSION", payload={},
    )
    assert closed["state"]["game_status"] == "CLOSED"
    with pytest.raises(Gone):
        service.command(
            session_id=host["session_id"], player=player, command_id="reset-closed-room-01",
            expected_version=2, command_type="RESET_SCENARIO", payload={"scenario_id": "SURGE"},
        )


def test_rule_creation_score_cannot_be_farmed_by_deleting_rules(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    state_version = host["version"]
    for index in range(24):
        current = service.repository.get_session_by_id(host["session_id"])
        payload = allowed_rule_payload(host, name=f"Law {index + 1}")
        added, _ = service.command(
            session_id=host["session_id"],
            player=player,
            command_id=f"law-farm-add-{index:02d}",
            expected_version=current["version"],
            command_type="ADD_RULE",
            payload=payload,
        )
        current = service.repository.get_session_by_id(host["session_id"])
        removed, _ = service.command(
            session_id=host["session_id"],
            player=player,
            command_id=f"law-farm-del-{index:02d}",
            expected_version=current["version"],
            command_type="DELETE_RULE",
            payload={"rule_id": added["state"]["rules"][-1]["id"]},
        )
    final = service.repository.get_session_by_id(host["session_id"])
    assert final["state"]["rules"] == []
    assert final["state"]["total_rules_created"] == 24
    assert final["state"]["players"][0]["stats"]["rules_created"] == 24
    assert final["state"]["players"][0]["stats"]["score"] == 240
    with pytest.raises(ValidationFailure):
        service.command(
            session_id=host["session_id"],
            player=player,
            command_id="law-farm-add-extra",
            expected_version=final["version"],
            command_type="ADD_RULE",
            payload=allowed_rule_payload(host, name="Law 25"),
        )


def test_host_forced_cycle_does_not_award_points_to_the_active_player(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    host_player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    first, _ = service.command(
        session_id=host["session_id"],
        player=host_player,
        command_id="host-normal-cycle-0001",
        expected_version=guest["version"],
        command_type="RUN_CYCLE",
        payload={},
    )
    assert first["state"]["selected_player"] == 1

    current = service.repository.get_session_by_id(host["session_id"])
    result, duplicate = service.command(
        session_id=host["session_id"],
        player=host_player,
        command_id="host-forced-cycle-0001",
        expected_version=current["version"],
        command_type="RUN_CYCLE",
        payload={},
    )
    assert duplicate is False
    host_stats = next(player["stats"] for player in result["state"]["players"] if player["id"] == host["player_id"])
    guest_stats = next(player["stats"] for player in result["state"]["players"] if player["id"] == guest["player_id"])
    assert host_stats["cycles_advanced"] == 1
    assert guest_stats["cycles_advanced"] == 0
    assert host_stats["score"] == 3
    assert guest_stats["score"] == 0


def test_legacy_session_players_receive_safe_stats_defaults(service):
    host = service.create_session("LegacyHost", "HARMONY")
    stored = service.repository.get_session_by_id(host["session_id"])
    for participant in stored["state"]["players"]:
        participant.pop("stats", None)
    with service.repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET state_json=? WHERE id=?",
            (service.repository.encode_state(stored["state"]), host["session_id"]),
        )
    result, _ = service.command(
        session_id=host["session_id"],
        player={"id": host["player_id"], "display_name": "LegacyHost", "role": "HOST"},
        command_id="legacy-stats-normalize-001",
        expected_version=1,
        command_type="ADD_NODE",
        payload={},
    )
    stats = result["state"]["players"][0]["stats"]
    assert stats == {"score": 0, "rules_created": 0, "cycles_advanced": 0, "missions_completed": 0}


def test_rematch_resets_all_player_score_and_lifetime_law_budget(service):
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    result, _ = service.command(
        session_id=host["session_id"],
        player={"id": host["player_id"], "display_name": "Host", "role": "HOST"},
        command_id="rematch-reset-player-stats",
        expected_version=guest["version"],
        command_type="RESET_SCENARIO",
        payload={"scenario_id": "SURGE"},
    )
    assert result["state"]["total_rules_created"] == 0
    assert all(
        player["stats"] == {"score": 0, "rules_created": 0, "cycles_advanced": 0, "missions_completed": 0}
        for player in result["state"]["players"]
    )


def test_concurrent_retry_of_same_command_mutates_exactly_once(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}
    payload = allowed_rule_payload(host, name="Concurrent law")

    def send_retry(_):
        return service.command(
            session_id=host["session_id"],
            player=player,
            command_id="parallel-same-command-0001",
            expected_version=host["version"],
            command_type="ADD_RULE",
            payload=payload,
        )

    with ThreadPoolExecutor(max_workers=12) as executor:
        results = list(executor.map(send_retry, range(12)))

    duplicate_flags = [duplicate for _, duplicate in results]
    persisted = service.repository.get_session_by_id(host["session_id"])
    assert duplicate_flags.count(False) == 1
    assert duplicate_flags.count(True) == 11
    assert persisted["version"] == host["version"] + 1
    assert len(persisted["state"]["rules"]) == 1
    assert persisted["state"]["total_rules_created"] == 1


def test_concurrent_different_commands_with_same_version_accept_only_one(service):
    host = service.create_session("Host", "HARMONY")
    player = {"id": host["player_id"], "display_name": "Host", "role": "HOST"}

    def send_distinct(index):
        try:
            service.command(
                session_id=host["session_id"],
                player=player,
                command_id=f"parallel-distinct-command-{index:02d}",
                expected_version=host["version"],
                command_type="ADD_NODE",
                payload={},
            )
            return "accepted"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=12) as executor:
        outcomes = list(executor.map(send_distinct, range(12)))

    persisted = service.repository.get_session_by_id(host["session_id"])
    assert outcomes.count("accepted") == 1
    assert outcomes.count("conflict") == 11
    assert persisted["version"] == host["version"] + 1
    assert len(persisted["state"]["nodes"]) == 6
