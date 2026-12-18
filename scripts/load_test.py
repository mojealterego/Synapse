from __future__ import annotations

import asyncio
import json
import os
import resource
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from statistics import median

import httpx

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * q)))
    return round(ordered[index], 2)


async def measure(base_url: str, *, players: int, reads_per_player: int, max_in_flight: int) -> dict:
    timeout = httpx.Timeout(15.0, connect=5.0)
    limits = httpx.Limits(max_connections=max_in_flight + 8, max_keepalive_connections=max_in_flight)
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        created = await client.post(f"{base_url}/v1/sessions", json={"display_name": "LoadHost", "scenario_id": "HARMONY"})
        if created.status_code != 201:
            raise RuntimeError(f"Room creation failed: HTTP {created.status_code}")
        host = created.json()
        participants = [host]
        for index in range(1, players):
            response = await client.post(
                f"{base_url}/v1/sessions/{host['room_code']}/join",
                json={"display_name": f"Load{index:02d}"},
            )
            if response.status_code != 200:
                raise RuntimeError(f"Join failed: HTTP {response.status_code}")
            participants.append(response.json())

        url = f"{base_url}/v1/sessions/{host['session_id']}/state"
        requests = [
            {"Authorization": f"Bearer {person['token']}"}
            for person in participants for _ in range(reads_per_player)
        ]
        statuses: Counter[int] = Counter()
        latencies: list[float] = []
        failures: list[str] = []
        semaphore = asyncio.Semaphore(max(1, max_in_flight))
        started = time.perf_counter()

        async def read_one(headers: dict[str, str]) -> None:
            async with semaphore:
                tick = time.perf_counter()
                try:
                    response = await client.get(url, headers=headers)
                    statuses[response.status_code] += 1
                    if response.status_code != 200:
                        failures.append(f"read returned HTTP {response.status_code}")
                    else:
                        body = response.json()
                        if "private_fragments" in body.get("state", {}) or "private_view" not in body:
                            failures.append("unsafe or incomplete player projection")
                except Exception as exc:
                    failures.append(type(exc).__name__)
                finally:
                    latencies.append((time.perf_counter() - tick) * 1000)

        await asyncio.gather(*(read_one(headers) for headers in requests))
        elapsed = time.perf_counter() - started

        fresh = await client.get(url, headers={"Authorization": f"Bearer {host['token']}"})
        if fresh.status_code != 200:
            raise RuntimeError("Unable to read authoritative state before write contention test")
        version = fresh.json()["version"]
        command_url = f"{base_url}/v1/sessions/{host['session_id']}/commands"
        writes: Counter[int] = Counter()

        async def compete(index: int) -> None:
            response = await client.post(command_url, headers={"Authorization": f"Bearer {host['token']}"}, json={
                "command_id": f"load-race-{index:04d}",
                "expected_version": version,
                "type": "ADD_NODE",
                "payload": {},
            })
            writes[response.status_code] += 1

        await asyncio.gather(*(compete(index) for index in range(16)))
        if writes[200] != 1 or writes[409] != 15:
            failures.append(f"expected one accepted write and fifteen conflicts, got {dict(writes)}")

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {
            "players": len(participants),
            "read_requests": len(requests),
            "max_in_flight": max_in_flight,
            "elapsed_seconds": round(elapsed, 3),
            "throughput_rps": round(len(requests) / max(elapsed, 0.001), 2),
            "read_statuses": dict(statuses),
            "latency_ms": {"p50": percentile(latencies, 0.50), "p95": percentile(latencies, 0.95), "p99": percentile(latencies, 0.99), "max": round(max(latencies, default=0), 2)},
            "write_contention_statuses": dict(writes),
            "process_peak_rss_kib": int(rss),
            "failures": failures,
        }


def main() -> int:
    port = free_port()
    players = max(2, min(12, int(os.getenv("PLAYER_COUNT", "12"))))
    reads = max(1, int(os.getenv("READS_PER_PLAYER", "35")))
    concurrency = max(1, min(128, int(os.getenv("MAX_IN_FLIGHT", "24"))))
    with tempfile.TemporaryDirectory(prefix="synapse-load-") as directory:
        env = os.environ.copy()
        env.update({
            "PYTHONPATH": str(ROOT / "src"),
            "APP_ENV": "development",
            "JWT_SECRET": "local-load-test-secret-" + "x" * 40,
            "DATABASE_PATH": str(Path(directory) / "load.sqlite3"),
            "CORS_ORIGINS": "http://localhost",
            "RATE_LIMIT_REQUESTS": "1000",
            "RATE_LIMIT_WINDOW_SECONDS": "60",
        })
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "synapse_server.api:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Uvicorn exited before load test")
                try:
                    response = httpx.get(f"{base}/health/ready", timeout=0.25)
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("API readiness timeout")
            result = asyncio.run(measure(base, players=players, reads_per_player=reads, max_in_flight=concurrency))
            print(json.dumps(result, indent=2))
            return 1 if result["failures"] else 0
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
