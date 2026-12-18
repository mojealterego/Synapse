from __future__ import annotations

from copy import deepcopy
from typing import Any

from .errors import ValidationFailure
from .schemas import Effect, ScenarioId, Trigger

RULE_LIMIT = 24
NODE_LIMIT = 8
EVENT_LIMIT = 50
RULE_NAME_MAX = 48

SCENARIOS: dict[str, dict[str, Any]] = {
    ScenarioId.HARMONY.value: {
        "title": "Punkt równowagi",
        "description": "Średnia energii 45–60, rozstęp nie większy niż 24.",
        "limit": 10,
    },
    ScenarioId.SURGE.value: {
        "title": "Krytyczny rezonans",
        "description": "Średnia energia co najmniej 70 i trzy węzły na poziomie 65+.",
        "limit": 12,
    },
    ScenarioId.SURVIVAL.value: {
        "title": "Granica przetrwania",
        "description": "Przetrwaj osiem cykli, utrzymując energię w przedziale 25–80.",
        "limit": 10,
    },
}

NODE_COLORS = ["#b8ff6a", "#61d9ff", "#b99aff", "#ffb36b", "#ff7fa8", "#f4e36a"]


def clamp(value: float) -> int:
    return max(0, min(100, round(value)))


def average_energy(nodes: list[dict[str, Any]]) -> float:
    return sum(int(node["energy"]) for node in nodes) / max(1, len(nodes))


def create_initial_state(scenario_id: str, host: dict[str, str]) -> dict[str, Any]:
    if scenario_id not in SCENARIOS:
        raise ValidationFailure("Unknown scenario")
    nodes = [
        {"id": 1, "label": "ŹRÓDŁO", "energy": 78, "color": NODE_COLORS[0]},
        {"id": 2, "label": "WĘZEŁ A", "energy": 44, "color": NODE_COLORS[1]},
        {"id": 3, "label": "WĘZEŁ B", "energy": 62, "color": NODE_COLORS[2]},
        {"id": 4, "label": "PAMIĘĆ", "energy": 31, "color": NODE_COLORS[4]},
        {"id": 5, "label": "RDZEŃ", "energy": 55, "color": NODE_COLORS[3]},
    ]
    host_player = {
        **host,
        "stats": {"score": 0, "rules_created": 0, "cycles_advanced": 0},
    }
    return {
        "schema": "synapse-state-v1",
        "scenario_id": scenario_id,
        "game_status": "ACTIVE",
        "results": None,
        "phase": 1,
        "total_cycles": 0,
        "selected_player": 0,
        "nodes": nodes,
        "rules": [],
        "total_rules_created": 0,
        "players": [host_player],
        "private_fragments": {},
        "memory": [node["energy"] for node in nodes],
        "last_changed_node": None,
        "events": [{"id": 1, "cycle": 1, "kind": "SYSTEM", "title": "Świat został utworzony", "detail": "Autorytatywna sesja SYNAPSE jest gotowa."}],
        "next_event_id": 2,
    }


def add_event(state: dict[str, Any], kind: str, title: str, detail: str) -> None:
    state["events"].insert(0, {
        "id": state["next_event_id"], "cycle": state["phase"],
        "kind": kind, "title": title[:100], "detail": detail[:500],
    })
    state["events"] = state["events"][:EVENT_LIMIT]
    state["next_event_id"] += 1


def conflict_key(rule: dict[str, Any]) -> tuple[Any, ...]:
    trigger = rule["trigger"]
    threshold = rule["threshold"] if trigger in (Trigger.ENERGY_ABOVE.value, Trigger.ENERGY_BELOW.value) else None
    return (trigger, threshold, rule.get("source_node_id"), rule.get("target_node_id"))


def validate_rule_payload(payload: dict[str, Any], author: dict[str, str], next_id: int) -> dict[str, Any]:
    allowed = {"name", "trigger", "effect", "threshold", "magnitude", "priority", "cooldown", "source_node_id", "target_node_id"}
    if set(payload) - allowed:
        raise ValidationFailure("Unknown rule fields", details={"fields": sorted(set(payload) - allowed)})
    name = payload.get("name")
    trigger = payload.get("trigger")
    effect = payload.get("effect")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > RULE_NAME_MAX:
        raise ValidationFailure("Rule name must contain 1–48 characters")
    if trigger not in {x.value for x in Trigger} or effect not in {x.value for x in Effect}:
        raise ValidationFailure("Unknown trigger or effect")

    def int_field(key: str, default: int, low: int, high: int) -> int:
        value = payload.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValidationFailure(f"{key} must be an integer between {low} and {high}")
        return value

    def optional_node_id(key: str) -> int | None:
        value = payload.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= NODE_LIMIT:
            raise ValidationFailure(f"{key} must be a positive node ID no greater than {NODE_LIMIT}")
        return value

    source_node_id = optional_node_id("source_node_id")
    target_node_id = optional_node_id("target_node_id")
    if effect == Effect.TRANSFER_NEXT.value and source_node_id is not None and source_node_id == target_node_id:
        raise ValidationFailure("TRANSFER_NEXT source and target nodes must be different")

    return {
        "id": next_id,
        "name": name.strip(),
        "trigger": trigger,
        "effect": effect,
        "threshold": int_field("threshold", 60, 0, 100),
        "magnitude": int_field("magnitude", 7, 1, 30),
        "priority": int_field("priority", 3, 1, 5),
        "cooldown": int_field("cooldown", 0, 0, 8),
        "source_node_id": source_node_id,
        "target_node_id": target_node_id,
        "last_fired_cycle": None,
        "active": True,
        "author_id": author["id"],
        "author": author["display_name"],
    }


def trigger_matches(rule: dict[str, Any], state: dict[str, Any]) -> bool:
    average = average_energy(state["nodes"])
    trigger = rule["trigger"]
    if trigger == Trigger.ALWAYS.value:
        return True
    if trigger == Trigger.ENERGY_ABOVE.value:
        return average > rule["threshold"]
    if trigger == Trigger.ENERGY_BELOW.value:
        return average < rule["threshold"]
    if trigger == Trigger.NODE_CHANGED.value:
        return state["last_changed_node"] is not None
    return False


def run_cycle(state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    next_state = deepcopy(state)
    if next_state["game_status"] != "ACTIVE":
        raise ValidationFailure("Scenario has already finished")
    rules = next_state["rules"]
    phase = next_state["phase"]
    selected_player = next_state["selected_player"]
    eligible = [
        rule for rule in rules
        if rule["active"] and trigger_matches(rule, next_state)
        and (rule["last_fired_cycle"] is None or phase - rule["last_fired_cycle"] > rule["cooldown"])
    ]
    groups: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
    for rule in eligible:
        groups.setdefault(conflict_key(rule), []).append(rule)
    winners: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    for group in groups.values():
        group.sort(key=lambda r: (-r["priority"], r["id"]))
        winners.append(group[0])
        suppressed.extend(group[1:])
    winners.sort(key=lambda r: (-r["priority"], r["id"]))

    before = [node["energy"] for node in next_state["nodes"]]
    nodes = next_state["nodes"]
    node_indexes = {node["id"]: index for index, node in enumerate(nodes)}
    fired_ids: set[int] = set()
    for rule in winners:
        automatic_source = (phase + rule["id"] + selected_player) % len(nodes)
        configured_source = rule.get("source_node_id")
        configured_target = rule.get("target_node_id")
        if configured_source is not None and configured_source not in node_indexes:
            raise ValidationFailure("A rule references a source node that no longer exists")
        if configured_target is not None and configured_target not in node_indexes:
            raise ValidationFailure("A rule references a target node that no longer exists")
        source = node_indexes[configured_source] if configured_source is not None else automatic_source
        target = node_indexes[configured_target] if configured_target is not None else (source + 1) % len(nodes)
        if rule["effect"] == Effect.TRANSFER_NEXT.value and source == target:
            if configured_source is None and configured_target is not None:
                source = (source + 1) % len(nodes)
            else:
                raise ValidationFailure("TRANSFER_NEXT source and target nodes must be different")
        target2 = (target + 1) % len(nodes)
        energy = nodes[source]["energy"]
        amount = rule["magnitude"]
        effect = rule["effect"]
        if effect == Effect.BOOST_TARGET.value:
            nodes[target]["energy"] = clamp(nodes[target]["energy"] + amount)
        elif effect == Effect.TRANSFER_NEXT.value:
            moved = min(amount, energy)
            nodes[source]["energy"] = clamp(energy - moved)
            nodes[target]["energy"] = clamp(nodes[target]["energy"] + moved)
        elif effect == Effect.DRAIN_SOURCE.value:
            nodes[source]["energy"] = clamp(energy - amount)
        elif effect == Effect.INVERT_SOURCE.value:
            nodes[source]["energy"] = clamp(100 - energy)
        elif effect == Effect.RESTORE_MEMORY.value:
            remembered = next_state["memory"][source]
            nodes[source]["energy"] = clamp(energy + (remembered - energy) * min(0.8, amount / 30))
        elif effect == Effect.SPREAD.value:
            nodes[target]["energy"] = clamp(nodes[target]["energy"] + amount)
            nodes[target2]["energy"] = clamp(nodes[target2]["energy"] + max(1, amount // 2))
        fired_ids.add(rule["id"])

    changed = [i for i, node in enumerate(nodes) if node["energy"] != before[i]]
    for rule in next_state["rules"]:
        if rule["id"] in fired_ids:
            rule["last_fired_cycle"] = phase
    next_state["memory"] = before
    next_state["last_changed_node"] = changed[-1] if changed else None
    next_state["phase"] += 1
    next_state["total_cycles"] += 1
    actor = next_state["players"][selected_player]
    next_state["selected_player"] = (selected_player + 1) % len(next_state["players"])
    add_event(next_state, "CYCLE", "Cykl symulacji zakończony", f"{len(fired_ids)} praw wykonanych · {len(changed)} węzłów zmienionych · tura: {actor['display_name']}")
    if suppressed:
        add_event(next_state, "CONFLICT", "Rozstrzygnięto konflikt praw", ", ".join(rule["name"] for rule in suppressed) + " pominięto według priorytetu.")

    outcome = evaluate_scenario(next_state)
    limit = SCENARIOS[next_state["scenario_id"]]["limit"]
    if outcome["won"]:
        next_state["game_status"] = "WON"
        add_event(next_state, "GAME", "CEL OSIĄGNIĘTY", SCENARIOS[next_state["scenario_id"]]["title"])
    elif next_state["total_cycles"] >= limit:
        next_state["game_status"] = "LOST"
        add_event(next_state, "GAME", "LIMIT CYKLI WYKORZYSTANY", "Nie osiągnięto celu scenariusza.")
    return next_state, {"fired": len(fired_ids), "suppressed": len(suppressed), "changed": len(changed), "outcome": outcome}


def evaluate_scenario(state: dict[str, Any]) -> dict[str, Any]:
    energies = [node["energy"] for node in state["nodes"]]
    average = average_energy(state["nodes"])
    spread = max(energies) - min(energies)
    safe = sum(25 <= energy <= 80 for energy in energies)
    scenario = state["scenario_id"]
    if scenario == ScenarioId.HARMONY.value:
        won = 45 <= average <= 60 and spread <= 24
        progress = 100 if won else clamp(100 - abs(average - 52.5) * 3 - max(0, spread - 24) * 2)
    elif scenario == ScenarioId.SURGE.value:
        high = sum(energy >= 65 for energy in energies)
        won = average >= 70 and high >= 3
        progress = 100 if won else clamp(min(100, average / 70 * 65 + high / 3 * 35))
    else:
        won = state["total_cycles"] >= 8 and safe == len(energies)
        progress = 100 if won else clamp(min(100, state["total_cycles"] / 8 * 75 + safe / len(energies) * 25))
    return {"progress": progress, "won": won, "average": average, "spread": spread, "safe_nodes": safe}
