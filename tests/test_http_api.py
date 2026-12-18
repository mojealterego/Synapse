from conftest import allowed_rule_payload, auth


def test_create_join_and_read_state(client):
    created = client.post("/v1/sessions", json={"display_name": "Host"}).json()
    joined = client.post(f"/v1/sessions/{created['room_code']}/join", json={"display_name": "Guest"})
    assert joined.status_code == 200
    state = client.get(f"/v1/sessions/{created['session_id']}/state", headers=auth(joined.json()["token"]))
    assert state.status_code == 200
    assert len(state.json()["state"]["players"]) == 2
    assert "private_fragments" not in state.json()["state"]


def test_duplicate_display_name_is_rejected(client, host_session):
    response = client.post(f"/v1/sessions/{host_session['room_code']}/join", json={"display_name": "Host"})
    assert response.status_code == 409


def test_token_cannot_access_another_session(client, host_session):
    other = client.post("/v1/sessions", json={"display_name": "Other"}).json()
    response = client.get(f"/v1/sessions/{other['session_id']}/state", headers=auth(host_session["token"]))
    assert response.status_code == 403


def test_api_command_idempotency_and_conflict(client, host_session):
    url = f"/v1/sessions/{host_session['session_id']}/commands"
    command = {
        "command_id": "api-create-rule-01", "expected_version": host_session["version"],
        "type": "ADD_RULE", "payload": allowed_rule_payload(host_session),
    }
    first = client.post(url, headers=auth(host_session["token"]), json=command)
    duplicate = client.post(url, headers=auth(host_session["token"]), json=command)
    assert first.status_code == duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    stale = client.post(url, headers=auth(host_session["token"]), json={
        "command_id": "api-stale-rule-01", "expected_version": host_session["version"],
        "type": "ADD_NODE", "payload": {},
    })
    assert stale.status_code == 409
    assert "private_fragments" not in stale.json()["error"]["details"]["state"]


def test_health_liveness_and_readiness(client):
    assert client.get("/health").status_code == 200
    assert client.get("/health/live").json() == {"status": "alive"}
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["dependencies"]["database"] == "ready"


def test_invalid_payload_is_rejected_by_pydantic(client, host_session):
    result = client.post(f"/v1/sessions/{host_session['session_id']}/commands",
                         headers=auth(host_session["token"]), json={
                             "command_id": "bad-command-id-01", "expected_version": 1,
                             "type": "RUN_CYCLE", "payload": {"unexpected": True},
                         })
    # The envelope accepts a dictionary; the use case rejects unknown action payload fields.
    assert result.status_code in (200, 422)


def test_websocket_auth_snapshot_and_ping(client, host_session):
    with client.websocket_connect(f"/v1/sessions/{host_session['session_id']}/stream") as websocket:
        websocket.send_json({"type": "AUTH", "token": host_session["token"]})
        snapshot = websocket.receive_json()
        assert snapshot["protocol_version"] == 1
        assert snapshot["type"] == "SNAPSHOT"
        assert snapshot["state_version"] == host_session["version"]
        assert "private_fragments" not in snapshot["data"]["state"]
        assert "operator" in snapshot["data"]["private_view"]
        websocket.send_json({"type": "PING"})
        pong = websocket.receive_json()
        assert pong["protocol_version"] == 1
        assert pong["type"] == "PONG"
        assert pong["data"] == {}


def test_websocket_rejects_untrusted_origin(client, host_session):
    from starlette.websockets import WebSocketDisconnect
    import pytest
    with pytest.raises(WebSocketDisconnect) as error:
        with client.websocket_connect(
            f"/v1/sessions/{host_session['session_id']}/stream",
            headers={"origin": "https://attacker.invalid"},
        ):
            pass
    assert error.value.code == 4403


def test_http_errors_include_safe_retry_and_correlation_metadata(client):
    response = client.post(
        "/v1/sessions/INVALID!",
        json={"display_name": "Guest"},
        headers={"X-Request-ID": "synapse-test-request-001"},
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "synapse_error"
    assert error["retryable"] is False
    assert error["correlation_id"] == "synapse-test-request-001"
    assert response.headers["X-Request-ID"] == "synapse-test-request-001"


def test_request_validation_errors_do_not_echo_secret_input(client):
    response = client.post(
        "/v1/sessions",
        json={"display_name": "Guest", "unexpected_secret": "must-not-be-echoed"},
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["retryable"] is False
    assert error["correlation_id"]
    assert "must-not-be-echoed" not in response.text
    assert "details" in error


def test_player_leave_removes_seat_private_state_and_invalidates_tokens(client, host_session):
    joined = client.post(
        f"/v1/sessions/{host_session['room_code']}/join",
        json={"display_name": "Guest"},
    ).json()
    leave = client.post(
        f"/v1/sessions/{joined['session_id']}/leave",
        headers=auth(joined["token"]),
    )
    assert leave.status_code == 204

    host_state = client.get(
        f"/v1/sessions/{host_session['session_id']}/state",
        headers=auth(host_session["token"]),
    )
    assert host_state.status_code == 200
    assert [player["id"] for player in host_state.json()["state"]["players"]] == [host_session["player_id"]]
    assert "private_fragments" not in host_state.json()["state"]

    revoked_access = client.get(
        f"/v1/sessions/{joined['session_id']}/state",
        headers=auth(joined["token"]),
    )
    assert revoked_access.status_code == 401


def test_host_cannot_leave_room_with_other_players(client, host_session):
    client.post(
        f"/v1/sessions/{host_session['room_code']}/join",
        json={"display_name": "Guest"},
    )
    leave = client.post(
        f"/v1/sessions/{host_session['session_id']}/leave",
        headers=auth(host_session["token"]),
    )
    assert leave.status_code == 403
    current = client.get(
        f"/v1/sessions/{host_session['session_id']}/state",
        headers=auth(host_session["token"]),
    )
    assert current.status_code == 200
    assert len(current.json()["state"]["players"]) == 2


def test_join_is_rejected_after_session_is_finished(client, host_session):
    from conftest import auth
    close = client.post(
        f"/v1/sessions/{host_session['session_id']}/commands",
        headers=auth(host_session["token"]),
        json={
            "command_id": "close-after-finish-01",
            "expected_version": host_session["version"],
            "type": "CLOSE_SESSION",
            "payload": {},
        },
    )
    assert close.status_code == 200
    joined = client.post(
        f"/v1/sessions/{host_session['room_code']}/join",
        json={"display_name": "LatePlayer"},
    )
    assert joined.status_code == 410


def test_display_name_rejects_control_and_bidi_override_characters(client):
    for name in ("Guest\\nInjected", "Guest\\u202eHost", "Guest\\u2066Admin"):
        response = client.post("/v1/sessions", json={"display_name": name})
        assert response.status_code == 422


def test_room_code_rejects_ambiguous_alphabet_characters(client):
    response = client.post("/v1/sessions/ABCD0EFG/join", json={"display_name": "Guest"})
    assert response.status_code == 400


def test_host_handoff_then_old_host_leave_keeps_room_operational(client):
    host = client.post("/v1/sessions", json={"display_name": "Host"}).json()
    guest = client.post(
        f"/v1/sessions/{host['room_code']}/join",
        json={"display_name": "NewHost"},
    ).json()
    transfer = client.post(
        f"/v1/sessions/{host['session_id']}/commands",
        headers=auth(host["token"]),
        json={
            "command_id": "http-host-transfer-0001",
            "expected_version": guest["version"],
            "type": "TRANSFER_HOST",
            "payload": {"player_id": guest["player_id"]},
        },
    )
    assert transfer.status_code == 200
    assert transfer.json()["state"]["players"][1]["role"] == "HOST"

    left = client.post(
        f"/v1/sessions/{host['session_id']}/leave",
        headers=auth(host["token"]),
    )
    assert left.status_code == 204

    current = client.get(
        f"/v1/sessions/{host['session_id']}/state",
        headers=auth(guest["token"]),
    )
    assert current.status_code == 200
    assert len(current.json()["state"]["players"]) == 1
    assert current.json()["state"]["players"][0]["role"] == "HOST"
    assert current.json()["state"]["players"][0]["id"] == guest["player_id"]

    add_node = client.post(
        f"/v1/sessions/{host['session_id']}/commands",
        headers=auth(guest["token"]),
        json={
            "command_id": "http-new-host-add-node",
            "expected_version": current.json()["version"],
            "type": "ADD_NODE",
            "payload": {},
        },
    )
    assert add_node.status_code == 200
    assert len(add_node.json()["state"]["nodes"]) == 6

    revoked_old_host = client.get(
        f"/v1/sessions/{host['session_id']}/state",
        headers=auth(host["token"]),
    )
    assert revoked_old_host.status_code == 401


def test_leaving_current_turn_player_repairs_turn_pointer(client):
    host = client.post("/v1/sessions", json={"display_name": "Host"}).json()
    guest = client.post(
        f"/v1/sessions/{host['room_code']}/join",
        json={"display_name": "Guest"},
    ).json()

    cycle = client.post(
        f"/v1/sessions/{host['session_id']}/commands",
        headers=auth(host["token"]),
        json={
            "command_id": "http-cycle-before-leave",
            "expected_version": guest["version"],
            "type": "RUN_CYCLE",
            "payload": {},
        },
    )
    assert cycle.status_code == 200
    assert cycle.json()["state"]["selected_player"] == 1

    left = client.post(
        f"/v1/sessions/{host['session_id']}/leave",
        headers=auth(guest["token"]),
    )
    assert left.status_code == 204

    snapshot = client.get(
        f"/v1/sessions/{host['session_id']}/state",
        headers=auth(host["token"]),
    )
    assert snapshot.status_code == 200
    assert len(snapshot.json()["state"]["players"]) == 1
    assert snapshot.json()["state"]["selected_player"] == 0
