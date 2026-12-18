from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OPERATORS = {
    "CAUSE": {"BOOST_TARGET", "DRAIN_SOURCE"},
    "FLOW": {"TRANSFER_NEXT", "SPREAD"},
    "TIME": {"RESTORE_MEMORY"},
    "FORM": {"INVERT_SOURCE"},
    "MEMORY": {"RESTORE_MEMORY", "DRAIN_SOURCE"},
    "EXCEPTION": {"INVERT_SOURCE", "SPREAD", "DRAIN_SOURCE"},
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def require(response: httpx.Response, expected: int, step: str) -> dict:
    if response.status_code != expected:
        raise RuntimeError(f"{step}: expected HTTP {expected}, got {response.status_code}")
    return response.json() if response.content else {}


def main() -> int:
    port = free_port()
    with tempfile.TemporaryDirectory(prefix="synapse-smoke-") as directory:
        env = os.environ.copy()
        env.update({
            "PYTHONPATH": str(ROOT / "src"),
            "APP_ENV": "development",
            "JWT_SECRET": secrets.token_urlsafe(48),
            "DATABASE_PATH": str(Path(directory) / "smoke.sqlite3"),
            "CORS_ORIGINS": "http://localhost",
            "RATE_LIMIT_REQUESTS": "500",
        })
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "synapse_server.api:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(timeout=5.0) as client:
                for _ in range(80):
                    if process.poll() is not None:
                        output = process.stdout.read() if process.stdout else ""
                        raise RuntimeError(f"Uvicorn exited before readiness: {output[-4000:]}")
                    try:
                        ready = client.get(f"{base}/health/ready")
                        if ready.status_code == 200:
                            break
                    except httpx.HTTPError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("API did not become ready")

                host = require(client.post(f"{base}/v1/sessions", json={"display_name": "SmokeHost", "scenario_id": "HARMONY"}), 201, "create")
                guest = require(client.post(f"{base}/v1/sessions/{host['room_code']}/join", json={"display_name": "SmokeGuest"}), 200, "join")
                if "private_fragments" in guest["state"] or host["private_view"] == guest["private_view"]:
                    raise AssertionError("Private projections were exposed or duplicated")
                headers = {"Authorization": f"Bearer {guest['token']}"}
                snapshot = require(client.get(f"{base}/v1/sessions/{guest['session_id']}/state", headers=headers), 200, "snapshot")
                if snapshot["private_view"] != guest["private_view"]:
                    raise AssertionError("Player-specific private projection changed")

                operator = guest["private_view"]["operator"]
                effect = sorted(OPERATORS[operator])[0]
                trigger = "NODE_CHANGED" if operator == "MEMORY" else "ALWAYS"
                payload = {
                    "name": "Smoke rule", "trigger": trigger, "effect": effect,
                    "threshold": 60, "magnitude": 5, "priority": 2,
                    "cooldown": 1 if operator == "TIME" else 0,
                }
                command_url = f"{base}/v1/sessions/{guest['session_id']}/commands"
                command = {
                    "command_id": "smoke-command-0001", "expected_version": guest["version"],
                    "type": "ADD_RULE", "payload": payload,
                }
                first = require(client.post(command_url, headers=headers, json=command), 200, "command")
                duplicate = require(client.post(command_url, headers=headers, json=command), 200, "idempotent retry")
                if not duplicate["duplicate"] or first["version"] != duplicate["version"] or len(first["state"]["rules"]) != 1:
                    raise AssertionError("Idempotency receipt did not prevent duplicate mutation")

                stale = client.post(command_url, headers=headers, json={
                    "command_id": "smoke-stale-0001", "expected_version": guest["version"],
                    "type": "ADD_NODE", "payload": {},
                })
                if stale.status_code != 409:
                    raise AssertionError(f"Expected version conflict, got {stale.status_code}")
                if "private_fragments" in stale.json()["error"]["details"]["state"]:
                    raise AssertionError("Conflict response leaked private fragments")

                refreshed = require(client.post(
                    f"{base}/v1/sessions/{guest['session_id']}/refresh",
                    json={"refresh_token": guest["refresh_token"]},
                ), 200, "refresh")
                old_access = client.get(f"{base}/v1/sessions/{guest['session_id']}/state", headers=headers)
                if old_access.status_code != 401:
                    raise AssertionError("Old access token remained valid after refresh rotation")
                new_headers = {"Authorization": f"Bearer {refreshed['token']}"}
                require(client.get(f"{base}/v1/sessions/{guest['session_id']}/state", headers=new_headers), 200, "new access token")

                logout = client.post(f"{base}/v1/sessions/{guest['session_id']}/logout", headers=new_headers)
                if logout.status_code != 204:
                    raise AssertionError(f"Logout failed: HTTP {logout.status_code}")
                revoked = client.get(f"{base}/v1/sessions/{guest['session_id']}/state", headers=new_headers)
                if revoked.status_code != 401:
                    raise AssertionError("Logout did not revoke access token")

                print("SYNAPSE ASGI smoke PASS: create, join, private projection, command, idempotency, version conflict, refresh rotation and logout revocation")
                return 0
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if process.stdout:
                output = process.stdout.read()
                if "Traceback" in output and process.returncode not in (0, -15):
                    print(output[-4000:], file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
