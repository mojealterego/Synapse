from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("validate_contracts", ROOT / "tools" / "validate_contracts.py")
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ContractValidationTests(unittest.TestCase):
    def test_committed_contracts_pass(self) -> None:
        self.assertEqual(MODULE.validate(), [])

    def test_command_contract_rejects_unexpected_fields(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        self.assertIs(schema["additionalProperties"], False)

    def test_command_contract_matches_api_idempotency_and_version_guards(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        self.assertEqual(schema["properties"]["command_id"]["minLength"], 8)
        self.assertEqual(schema["properties"]["command_id"]["maxLength"], 80)
        self.assertEqual(schema["properties"]["expected_version"]["minimum"], 1)

    def test_add_rule_contract_supports_optional_node_routing(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        properties = schema["$defs"]["add_rule"]["properties"]
        self.assertEqual(properties["source_node_id"]["minimum"], 1)
        self.assertEqual(properties["target_node_id"]["maximum"], 8)
        self.assertNotIn("source_node_id", schema["$defs"]["add_rule"]["required"])

    def test_event_contract_matches_versioned_websocket_envelope(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "server-event.schema.json")
        self.assertEqual(set(schema["required"]), {"protocol_version", "event_id", "type", "state_version", "data"})
        self.assertEqual(set(schema["properties"]["type"]["enum"]), {"STATE", "PONG", "ERROR", "SNAPSHOT"})
        self.assertEqual(schema["properties"]["protocol_version"]["const"], 1)

    def test_error_contract_is_safe_and_machine_readable(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "error.schema.json")
        error = schema["properties"]["error"]
        self.assertIn("retryable", error["required"])
        self.assertIn("correlation_id", error["required"])
        self.assertIs(error["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
