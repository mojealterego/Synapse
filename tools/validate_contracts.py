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
        "required": {"protocol_version", "command_id", "expected_version", "type", "payload"},
        "enum_property": "type",
        "enum_values": {"ADD_RULE", "TOGGLE_RULE", "DELETE_RULE", "ADD_NODE", "RUN_CYCLE", "RESET_SCENARIO", "TRANSFER_HOST", "CLOSE_SESSION"},
    },
    "server-event.schema.json": {
        "required": {"protocol_version", "event_id", "type", "state_version", "data"},
        "enum_property": "type",
        "enum_values": {"STATE", "DISCONNECT", "PING", "PONG", "ERROR", "SNAPSHOT"},
    },
    "error.schema.json": {
        "required": {"code", "message", "retryable", "correlation_id"},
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
        if "command_id" in rules["required"]:
            if properties["command_id"].get("format") != "uuid":
                errors.append(f"{filename}: command_id must be UUID")
            if "expected_version" not in required:
                errors.append(f"{filename}: mutations must carry expected_version")
    return errors


if __name__ == "__main__":
    problems = validate()
    if problems:
        print("\n".join(f"ERROR: {item}" for item in problems), file=sys.stderr)
        raise SystemExit(1)
    print(f"PASS: {len(EXPECTED)} SYNAPSE contracts are structurally valid.")
