from __future__ import annotations

import hashlib
import json
import secrets
import time
from copy import deepcopy
from typing import Any

from .errors import Conflict, Forbidden, Gone, NotFound, ValidationFailure
from .rules_engine import NODE_COLORS, RULE_LIMIT, NODE_LIMIT, add_event, create_initial_state, run_cycle, validate_rule_payload
from .security import digest_token, issue_token, new_id, new_room_code

OPERATOR_EFFECTS: dict[str, frozenset[str]] = {
    "CAUSE": frozenset({"BOOST_TARGET", "DRAIN_SOURCE"}),
    "FLOW": frozenset({"TRANSFER_NEXT", "SPREAD"}),
    "TIME": frozenset({"RESTORE_MEMORY"}),
    "FORM": frozenset({"INVERT_SOURCE"}),
    "MEMORY": frozenset({"RESTORE_MEMORY", "DRAIN_SOURCE"}),
    "EXCEPTION": frozenset({"INVERT_SOURCE", "SPREAD", "DRAIN_SOURCE"}),
}


class SynapseService:
    def __init__(self, repository: Any, *, jwt_secret: str, jwt_ttl_seconds: int, refresh_ttl_seconds: int = 2_592_000):
        self.repository = repository
        self.jwt_secret = jwt_secret
        self.jwt_ttl_seconds = jwt_ttl_seconds
        self.refresh_ttl_seconds = refresh_ttl_seconds

    def _token(self, player: dict[str, str], session_id: str, role: str) -> str:
        return issue_token(secret=self.jwt_secret, ttl_seconds=self.jwt_ttl_seconds, player_id=player["id"], session_id=session_id, role=role, display_name=player["display_name"])

    def create_session(self, display_name: str, scenario_id: str) -> dict[str, Any]:
        session_id = new_id()
        host = {"id": new_id(), "display_name": display_name, "role": "HOST"}
        state = create_initial_state(scenario_id, host)
        state["private_fragments"] = {host["id"]: self._new_private_fragment(state)}
        now = int(time.time())
        for _ in range(8):
            room_code = new_room_code()
            token = self._token(host, session_id, "HOST")
            refresh_token = secrets.token_urlsafe(48)
            try:
                self.repository.create_session(session_id, room_code, state, host, digest_token(token), now, digest_token(refresh_token), now + self.refresh_ttl_seconds)
                return {"session_id": session_id, "room_code": room_code, "version": 1, "token": token, "refresh_token": refresh_token, "role": "HOST", "player_id": host["id"], "state": self.public_state(state), "private_view": deepcopy(state["private_fragments"][host["id"]])}
            except Exception as exc:
                if "UNIQUE constraint failed: sessions.room_code" not in str(exc):
                    raise
        raise Conflict("Could not allocate a unique room code")

    def join_session(self, room_code: str, display_name: str) -> dict[str, Any]:
        session = self.repository.get_session_by_code(room_code)
        if session["state"].get("game_status") != "ACTIVE":
            raise Gone("This scenario is not accepting new players")
        player = {
            "id": new_id(),
            "display_name": display_name,
            "role": "PLAYER",
            "stats": {"score": 0, "rules_created": 0, "cycles_advanced": 0},
        }
        token = self._token(player, session["id"], "PLAYER")
        refresh_token = secrets.token_urlsafe(48)
        fragment = self._new_private_fragment(session["state"])
        now = int(time.time())
        updated = self.repository.add_player(session["id"], player, digest_token(token), now, digest_token(refresh_token), fragment, now + self.refresh_ttl_seconds)
        return {"session_id": updated["id"], "room_code": updated["room_code"], "version": updated["version"], "token": token, "refresh_token": refresh_token, "role": "PLAYER", "player_id": player["id"], "state": self.public_state(updated["state"]), "private_view": deepcopy(fragment)}

    def refresh_session(self, session_id: str, refresh_token: str) -> dict[str, Any]:
        old_hash = digest_token(refresh_token)
        now = int(time.time())
        player = self.repository.find_player_by_refresh_hash(session_id, old_hash, now)
        access_token = self._token(player, session_id, player["role"])
        new_refresh_token = secrets.token_urlsafe(48)
        self.repository.rotate_player_tokens(session_id, player["id"], old_hash, digest_token(access_token), digest_token(new_refresh_token), now + self.refresh_ttl_seconds)
        session = self.repository.get_session_by_id(session_id)
        return {
            "session_id": session_id, "room_code": session["room_code"], "version": session["version"],
            "token": access_token, "refresh_token": new_refresh_token, "role": player["role"], "player_id": player["id"],
            "_rotated_player_id": player["id"], **self.project_state(session["state"], player["id"]),
        }

    @staticmethod
    def public_state(state: dict[str, Any]) -> dict[str, Any]:
        visible = deepcopy(state)
        visible.pop("private_fragments", None)
        return visible

    @staticmethod
    def _new_private_fragment(state: dict[str, Any]) -> dict[str, Any]:
        operators = ["CAUSE", "FLOW", "TIME", "FORM", "MEMORY", "EXCEPTION"]
        assigned = {
            fragment.get("operator")
            for fragment in state.get("private_fragments", {}).values()
            if isinstance(fragment, dict) and fragment.get("operator") in operators
        }
        available = [operator for operator in operators if operator not in assigned]
        operator = secrets.choice(available or operators)
        node_ids = [node["id"] for node in state["nodes"]]
        target_node = secrets.choice(node_ids)
        comparison = secrets.choice(["AT_LEAST", "AT_MOST"])
        threshold = secrets.choice([35, 45, 55, 65, 75])
        return {
            "operator": operator,
            "mission": {"type": "NODE_ENERGY", "node_id": target_node, "comparison": comparison, "threshold": threshold, "completed": False},
            "personal_score": 0,
        }

    @classmethod
    def project_state(cls, state: dict[str, Any], player_id: str) -> dict[str, Any]:
        fragment = state.get("private_fragments", {}).get(player_id)
        if fragment is None:
            raise Forbidden("Private player projection is unavailable")
        return {"state": cls.public_state(state), "private_view": deepcopy(fragment)}

    def get_player_snapshot(self, session_id: str, player_id: str) -> dict[str, Any]:
        session = self.repository.get_session_by_id(session_id)
        if not any(player["id"] == player_id for player in session["state"]["players"]):
            raise Forbidden("Player does not belong to this session")
        return {"session_id": session_id, "room_code": session["room_code"], "version": session["version"], **self.project_state(session["state"], player_id)}

    def logout(self, session_id: str, player_id: str) -> None:
        self.repository.revoke_player_tokens(session_id, player_id)

    def leave_session(self, session_id: str, player_id: str) -> dict[str, Any]:
        """Remove a player and their private projection in one repository transaction."""
        result = self.repository.remove_player(session_id, player_id, int(time.time()))
        return {
            "session_id": result["id"],
            "room_code": result["room_code"],
            "version": result["version"],
            "state": self.public_state(result["state"]),
        }

    def authenticate(self, session_id: str, player_id: str, token: str) -> dict[str, str]:
        return self.repository.authenticate_player(session_id, player_id, digest_token(token))

    def command(self, *, session_id: str, player: dict[str, str], command_id: str, expected_version: int, command_type: str, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def mutate(state: dict[str, Any]) -> dict[str, Any]:
            for participant in state.get("players", []):
                stats = participant.setdefault("stats", {})
                stats.setdefault("score", 0)
                stats.setdefault("rules_created", 0)
                stats.setdefault("cycles_advanced", 0)
            if not any(item["id"] == player["id"] for item in state["players"]):
                raise Forbidden("Player does not belong to this session")
            if state.get("game_status") == "CLOSED":
                raise Gone("This room has been permanently closed by its host")
            if state.get("game_status") in {"WON", "LOST"} and command_type not in {"RESET_SCENARIO", "CLOSE_SESSION"}:
                raise Gone("This scenario has finished; the host must start a rematch")
            if command_type == "ADD_RULE":
                if len(state["rules"]) >= RULE_LIMIT or int(state.get("total_rules_created", len(state["rules"]))) >= RULE_LIMIT:
                    raise ValidationFailure("Session reached the 24-rule creation limit for this match")
                rule = validate_rule_payload(payload, player, max((r["id"] for r in state["rules"]), default=0) + 1)
                valid_node_ids = {node["id"] for node in state["nodes"]}
                for field in ("source_node_id", "target_node_id"):
                    node_id = rule.get(field)
                    if node_id is not None and node_id not in valid_node_ids:
                        raise ValidationFailure(f"{field} references a node that does not exist")
                if rule["effect"] == "TRANSFER_NEXT" and rule.get("source_node_id") is not None and rule.get("source_node_id") == rule.get("target_node_id"):
                    raise ValidationFailure("TRANSFER_NEXT source and target nodes must be different")
                fragment = state.get("private_fragments", {}).get(player["id"], {})
                operator = fragment.get("operator") if isinstance(fragment, dict) else None
                if rule["effect"] not in OPERATOR_EFFECTS.get(operator, frozenset()):
                    raise Forbidden("Your private operator cannot create this effect")
                if operator == "TIME" and rule["cooldown"] < 1:
                    raise ValidationFailure("TIME operator requires a cooldown of at least one cycle")
                if operator == "MEMORY" and rule["trigger"] != "NODE_CHANGED":
                    raise ValidationFailure("MEMORY operator requires the NODE_CHANGED trigger")
                state["rules"].append(rule)
                state["total_rules_created"] = int(state.get("total_rules_created", len(state["rules"]) - 1)) + 1
                stats = next(item for item in state["players"] if item["id"] == player["id"])["stats"]
                stats["rules_created"] += 1
                stats["score"] += 10
                add_event(state, "LAW", "Nowe prawo ustanowione", rule["name"])
            elif command_type == "TOGGLE_RULE":
                rule_id = self._rule_id(payload)
                rule = next((r for r in state["rules"] if r["id"] == rule_id), None)
                if rule is None:
                    raise NotFound("Rule not found")
                if player["role"] != "HOST" and rule["author_id"] != player["id"]:
                    raise Forbidden("Only the author or host can change this rule")
                rule["active"] = not rule["active"]
                add_event(state, "LAW", "Prawo zmienione", rule["name"])
            elif command_type == "DELETE_RULE":
                rule_id = self._rule_id(payload)
                rule = next((r for r in state["rules"] if r["id"] == rule_id), None)
                if rule is None:
                    raise NotFound("Rule not found")
                if player["role"] != "HOST" and rule["author_id"] != player["id"]:
                    raise Forbidden("Only the author or host can delete this rule")
                state["rules"] = [r for r in state["rules"] if r["id"] != rule_id]
                add_event(state, "LAW", "Prawo usunięte", rule["name"])
            elif command_type == "ADD_NODE":
                if player["role"] != "HOST":
                    raise Forbidden("Only the host can change world topology")
                if payload:
                    raise ValidationFailure("ADD_NODE does not accept payload fields")
                if len(state["nodes"]) >= NODE_LIMIT:
                    raise ValidationFailure("Session reached the 8-node limit")
                node_id = max(n["id"] for n in state["nodes"]) + 1
                state["nodes"].append({"id": node_id, "label": f"WĘZEŁ {node_id}", "energy": 50, "color": NODE_COLORS[(node_id - 1) % len(NODE_COLORS)]})
                state["memory"].append(50)
                add_event(state, "SYSTEM", "Nowy węzeł dołączony", f"Węzeł {node_id}")
            elif command_type == "RUN_CYCLE":
                if payload:
                    raise ValidationFailure("RUN_CYCLE does not accept payload fields")
                active_index = state["selected_player"]
                active_player_id = state["players"][active_index]["id"]
                if player["id"] != active_player_id and player["role"] != "HOST":
                    raise Forbidden("It is not your turn to advance the world")
                state, _ = run_cycle(state)
                # A host may moderate/advance a stalled turn, but cannot farm points for another player.
                if player["id"] == active_player_id:
                    actor_stats = next(item for item in state["players"] if item["id"] == player["id"])["stats"]
                    actor_stats["cycles_advanced"] += 1
                    actor_stats["score"] += 3
                self._update_private_missions(state)
                if state["game_status"] in {"WON", "LOST"}:
                    self._finalize_results(state)
            elif command_type == "CLOSE_SESSION":
                if player["role"] != "HOST":
                    raise Forbidden("Only the host can close the room")
                if payload:
                    raise ValidationFailure("CLOSE_SESSION does not accept payload fields")
                if state.get("game_status") == "CLOSED":
                    raise Gone("This room is already closed")
                state["game_status"] = "CLOSED"
                add_event(state, "GAME", "POKÓJ ZAMKNIĘTY", "Host zakończył tę sesję. Kod pokoju nie przyjmuje nowych uczestników.")
            elif command_type == "TRANSFER_HOST":
                if player["role"] != "HOST":
                    raise Forbidden("Only the current host can transfer host ownership")
                if set(payload) != {"player_id"} or not isinstance(payload.get("player_id"), str):
                    raise ValidationFailure("TRANSFER_HOST requires exactly one player_id")
                target_id = payload["player_id"]
                if target_id == player["id"]:
                    raise ValidationFailure("Host cannot transfer ownership to themselves")
                target = next((item for item in state["players"] if item["id"] == target_id), None)
                if target is None:
                    raise NotFound("Target participant not found")
                if target["role"] != "PLAYER":
                    raise ValidationFailure("Target participant is not eligible for host transfer")
                current_host = next((item for item in state["players"] if item["role"] == "HOST"), None)
                if current_host is None or current_host["id"] != player["id"]:
                    raise Forbidden("Host ownership changed; refresh the session before retrying")
                current_host["role"] = "PLAYER"
                target["role"] = "HOST"
                add_event(state, "SYSTEM", "Przekazano zarządzanie pokojem", f"Nowy host: {target['display_name']}")
            elif command_type == "RESET_SCENARIO":
                if player["role"] != "HOST":
                    raise Forbidden("Only the host can reset the scenario")
                scenario = payload.get("scenario_id", state["scenario_id"])
                from .rules_engine import SCENARIOS
                if not isinstance(scenario, str) or scenario not in SCENARIOS or set(payload) - {"scenario_id"}:
                    raise ValidationFailure("Invalid scenario reset payload")
                host = next(p for p in state["players"] if p["role"] == "HOST")
                reset = create_initial_state(scenario, host)
                reset["players"] = [
                    {
                        **participant,
                        "stats": {"score": 0, "rules_created": 0, "cycles_advanced": 0},
                    }
                    for participant in state["players"]
                ]
                reset["results"] = None
                previous_fragments = state.get("private_fragments", {})
                reset_fragments = {}
                for participant in reset["players"]:
                    fresh_fragment = self._new_private_fragment({**reset, "private_fragments": reset_fragments})
                    previous_fragment = previous_fragments.get(participant["id"], {})
                    if isinstance(previous_fragment, dict) and isinstance(previous_fragment.get("operator"), str):
                        fresh_fragment["operator"] = previous_fragment["operator"]
                    reset_fragments[participant["id"]] = fresh_fragment
                reset["private_fragments"] = reset_fragments
                reset["selected_player"] = state["selected_player"] % len(reset["players"])
                reset["events"] = state["events"]
                reset["next_event_id"] = state["next_event_id"]
                add_event(reset, "GAME", "Nowy scenariusz rozpoczęty", SCENARIOS[scenario]["title"])
                state = reset
            else:
                raise ValidationFailure("Unsupported command")
            return state

        request_fingerprint = hashlib.sha256(json.dumps(
            {"command_type": command_type, "payload": payload},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        response, duplicate = self.repository.execute_idempotent(
            session_id=session_id, player_id=player["id"], command_id=command_id,
            expected_version=expected_version, now=int(time.time()),
            request_hash=request_fingerprint, mutate=mutate,
        )
        response.update(self.project_state(response["state"], player["id"]))
        return response, duplicate

    @staticmethod
    def _finalize_results(state: dict[str, Any]) -> None:
        """Publish only earned totals after the game ends, never private mission details."""
        results = []
        team_victory_bonus = 10 if state["game_status"] == "WON" else 0
        fragments = state.get("private_fragments", {})
        for participant in state.get("players", []):
            stats = participant.setdefault("stats", {})
            mission_bonus = int(fragments.get(participant["id"], {}).get("personal_score", 0)) * 5
            results.append({
                "player_id": participant["id"],
                "display_name": participant["display_name"],
                "score": int(stats.get("score", 0)) + mission_bonus + team_victory_bonus,
                "rules_created": int(stats.get("rules_created", 0)),
                "cycles_advanced": int(stats.get("cycles_advanced", 0)),
                "mission_bonus": mission_bonus,
                "team_victory_bonus": team_victory_bonus,
            })
        results.sort(key=lambda result: (
            -result["score"],
            -result["rules_created"],
            -result["cycles_advanced"],
            result["player_id"],
        ))
        for rank, result in enumerate(results, start=1):
            result["rank"] = rank
        state["results"] = results

    @staticmethod
    def _update_private_missions(state: dict[str, Any]) -> None:
        nodes = {node["id"]: node for node in state["nodes"]}
        for fragment in state.get("private_fragments", {}).values():
            mission = fragment.get("mission", {})
            if mission.get("completed") or mission.get("type") != "NODE_ENERGY":
                continue
            node = nodes.get(mission.get("node_id"))
            if node is None:
                continue
            energy = node["energy"]
            threshold = mission["threshold"]
            reached = energy >= threshold if mission["comparison"] == "AT_LEAST" else energy <= threshold
            if reached:
                mission["completed"] = True
                fragment["personal_score"] = int(fragment.get("personal_score", 0)) + 1

    @staticmethod
    def _rule_id(payload: dict[str, Any]) -> int:
        if set(payload) != {"rule_id"}:
            raise ValidationFailure("Exactly one rule_id field is required")
        value = payload["rule_id"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValidationFailure("rule_id must be a positive integer")
        return value
