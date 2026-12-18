#!/usr/bin/env python3
"""Dependency-free structural validation for committed SYNAPSE JSON contracts."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_DIR = ROOT / "contracts"
EXPECTED = {
    "command-envelope.schema.json": {
        "required": {"command_id", "expected_version", "type", "payload"},
        "enum_property": "type",
        "enum_values": {"ADD_RULE", "TOGGLE_RULE", "DELETE_RULE", "ADD_NODE", "RUN_CYCLE", "RESET_SCENARIO", "TRANSFER_HOST", "CLOSE_SESSION"},
    },
    "server-event.schema.json": {
        "required": {"protocol_version", "event_id", "type", "state_version", "data"},
        "enum_property": "type",
        "enum_values": {"STATE", "PONG", "ERROR", "SNAPSHOT"},
    },
    "error.schema.json": {
        "required": {"error"},
        "enum_property": None,
        "enum_values": set(),
    },
}


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.relative_to(ROOT)}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path.relative_to(ROOT)}: root must be an object")
    return value


def validate() -> list[str]:
    errors: list[str] = []
    actual = {p.name for p in CONTRACT_DIR.glob("*.schema.json")}
    if actual != set(EXPECTED):
        errors.append(f"contract set mismatch: expected {sorted(EXPECTED)}, got {sorted(actual)}")
    for filename, rules in EXPECTED.items():
        path = CONTRACT_DIR / filename
        if not path.is_file():
            errors.append(f"missing contract: {filename}")
            continue
        try:
            schema = load_json(path)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
            errors.append(f"{filename}: unsupported or missing JSON Schema draft")
        if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
            errors.append(f"{filename}: root must be a closed object")
        required = set(schema.get("required", []))
        if required != rules["required"]:
            errors.append(f"{filename}: required fields mismatch")
        properties = schema.get("properties", {})
        if not isinstance(properties, dict) or not rules["required"].issubset(properties):
            errors.append(f"{filename}: required properties are not fully declared")
            continue
        enum_property = rules["enum_property"]
        if enum_property:
            actual_enum = set(properties[enum_property].get("enum", []))
            if actual_enum != rules["enum_values"]:
                errors.append(f"{filename}: {enum_property} enum mismatch")
        if filename == "error.schema.json":
            error_schema = properties.get("error", {})
            error_required = {"code", "message", "retryable", "correlation_id"}
            if error_schema.get("type") != "object" or error_schema.get("additionalProperties") is not False:
                errors.append("error.schema.json: error must be a closed object")
            if not error_required.issubset(set(error_schema.get("required", []))):
                errors.append("error.schema.json: missing required error metadata")
            error_properties = error_schema.get("properties", {})
            if error_properties.get("retryable", {}).get("type") != "boolean":
                errors.append("error.schema.json: retryable must be boolean")
            if error_properties.get("correlation_id", {}).get("maxLength") != 80:
                errors.append("error.schema.json: correlation_id must be capped at 80 characters")
        elif filename == "command-envelope.schema.json":
            command_id = properties.get("command_id", {})
            if command_id.get("pattern") != "^[A-Za-z0-9._:-]+$" or command_id.get("minLength") != 8 or command_id.get("maxLength") != 80:
                errors.append("command-envelope.schema.json: command_id must match API contract (8-80 safe characters)")
            if properties.get("expected_version", {}).get("minimum") != 1:
                errors.append("command-envelope.schema.json: expected_version minimum must be 1")
            definitions = schema.get("$defs", {})
            expected_definitions = {"add_rule", "rule_reference", "empty_payload", "transfer_host", "reset_scenario"}
            if set(definitions) != expected_definitions:
                errors.append("command-envelope.schema.json: payload definition set mismatch")
            else:
                required_by_definition = {
                    "add_rule": {"name", "trigger", "effect"},
                    "rule_reference": {"rule_id"},
                    "empty_payload": set(),
                    "transfer_host": {"player_id"},
                    "reset_scenario": set(),
                }
                for name, required_fields in required_by_definition.items():
                    definition = definitions[name]
                    if definition.get("type") != "object" or definition.get("additionalProperties") is not False:
                        errors.append(f"command-envelope.schema.json: {name} must be a closed object")
                    if set(definition.get("required", [])) != required_fields:
                        errors.append(f"command-envelope.schema.json: {name} required fields mismatch")
                add_rule_properties = definitions["add_rule"].get("properties", {})
                for field in ("source_node_id", "target_node_id"):
                    if add_rule_properties.get(field, {}).get("minimum") != 1 or add_rule_properties.get(field, {}).get("maximum") != 8:
                        errors.append(f"command-envelope.schema.json: {field} must reference node IDs 1-8")
            conditions = schema.get("allOf", [])
            command_types = set()
            for condition in conditions:
                discriminator = condition.get("if", {}).get("properties", {}).get("type", {}).get("const")
                if discriminator:
                    command_types.add(discriminator)
                    if "$ref" not in condition.get("then", {}).get("properties", {}).get("payload", {}):
                        errors.append(f"command-envelope.schema.json: {discriminator} payload is not schema-bound")
            if command_types != rules["enum_values"]:
                errors.append("command-envelope.schema.json: every command must have exactly one payload condition")
        elif filename == "server-event.schema.json":
            if properties.get("protocol_version", {}).get("const") != 1:
                errors.append("server-event.schema.json: protocol_version must be fixed to 1")
            if properties.get("event_id", {}).get("format") != "uuid":
                errors.append("server-event.schema.json: event_id must be a UUID")
            if properties.get("state_version", {}).get("minimum") != 0:
                errors.append("server-event.schema.json: state_version must be non-negative")
            event_types = set()
            for condition in schema.get("allOf", []):
                discriminator = condition.get("if", {}).get("properties", {}).get("type", {}).get("const")
                if discriminator:
                    event_types.add(discriminator)
                    data_schema = condition.get("then", {}).get("properties", {}).get("data", {})
                    if data_schema.get("type") != "object":
                        errors.append(f"server-event.schema.json: {discriminator} must have object data")
            if event_types != rules["enum_values"]:
                errors.append("server-event.schema.json: every event type must have a data contract")
    return errors


if __name__ == "__main__":
    problems = validate()
    if problems:
        print("\n".join(f"ERROR: {item}" for item in problems), file=sys.stderr)
        raise SystemExit(1)
    print(f"PASS: {len(EXPECTED)} SYNAPSE contracts are structurally valid.")
