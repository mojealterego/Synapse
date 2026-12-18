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

    def test_command_id_matches_v03_compatibility_contract(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        command_id = schema["properties"]["command_id"]
        self.assertEqual(command_id["minLength"], 8)
        self.assertEqual(command_id["maxLength"], 80)
        self.assertEqual(schema["properties"]["expected_version"]["minimum"], 1)

    def test_command_payloads_are_closed_and_discriminated(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        self.assertEqual(set(schema["$defs"]), set(MODULE.EXPECTED_PAYLOAD_DEFS))
        self.assertEqual(len(schema["allOf"]), 8)
        for definition in schema["$defs"].values():
            self.assertIs(definition["additionalProperties"], False)

    def test_command_contract_rejects_unexpected_envelope_fields(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "command-envelope.schema.json")
        self.assertIs(schema["additionalProperties"], False)

    def test_event_contract_has_monotonic_state_version(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "server-event.schema.json")
        self.assertIn("state_version", schema["required"])
        self.assertGreaterEqual(schema["properties"]["state_version"]["minimum"], 0)

    def test_error_contract_is_safe_and_machine_readable(self) -> None:
        schema = MODULE.load_json(ROOT / "contracts" / "error.schema.json")
        self.assertIn("retryable", schema["required"])
        self.assertIn("correlation_id", schema["required"])


if __name__ == "__main__":
    unittest.main()
