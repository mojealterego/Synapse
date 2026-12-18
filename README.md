# SYNAPSE

**SYNAPSE is an authoritative multiplayer simulation game built around a living energy network.** Players create programmable rules, shape energy flows between connected nodes, resolve rule conflicts and pursue private operator missions. The PARADA mobile experience is the player-facing entry point.

The core loop is not a generic hidden-role party game. It is a social systems-puzzle: a shared world, asymmetric capabilities, public consequences and private objectives.

## The game

The world contains nodes with energy values from 0 to 100. Players author rules with triggers, effects, priority and cooldown. At each cycle the server evaluates eligible rules, resolves conflicts deterministically, applies effects and checks the active scenario.

### Scenarios

| Scenario | Victory condition | Cycle limit |
|---|---|---:|
| HARMONY — Punkt równowagi | average energy 45–60 and max-min spread no greater than 24 | 10 |
| SURGE — Krytyczny rezonans | average energy at least 70 and at least three nodes at 65+ | 12 |
| SURVIVAL — Granica przetrwania | after at least eight cycles every node remains in 25–80 | 10 |

### Mechanics

- **Triggers:** `ALWAYS`, `ENERGY_ABOVE`, `ENERGY_BELOW`, `NODE_CHANGED`.
- **Effects:** `BOOST_TARGET`, `TRANSFER_NEXT`, `DRAIN_SOURCE`, `INVERT_SOURCE`, `RESTORE_MEMORY`, `SPREAD`.
- **Operators:** `CAUSE`, `FLOW`, `TIME`, `FORM`, `MEMORY`, `EXCEPTION`. Each operator has a server-enforced effect allowlist.
- **Private objectives:** player-specific node-energy missions and personal score. Private fragments are projected only to the authenticated player.
- **Shared play:** players take turns advancing the world; rule authorship and host permissions are enforced server-side.

## Engineering principles

- Authoritative server: clients submit intent; server owns rules, turns, victory and private information.
- Clean Architecture: domain rules are independent from FastAPI, SQLAlchemy, Redis and UI.
- Durable idempotency receipts and optimistic state versions prevent duplicate or stale writes.
- Offline-first command queue preserves intent and the same command ID across retries; tokens are never stored in the queue.
- Public match score is server-derived: +10 for a committed law, +3 for advancing the active turn, +10 team-victory bonus, and +5 for a completed private mission. Mission contents remain private; the bonus is revealed only in final results.
- REST and WebSocket return per-player projections, never the raw aggregate.
- Leaving a room is an authenticated atomic operation: the seat, private mission, credentials and idempotency receipts are removed; the host must hand over ownership or close the room.
- Explicit UI states: `Idle`, `Loading`, `Success`, `Empty`, `Offline`, `Conflict`, `Error`.
- Secret-redacted structured logs, rate limits, bounded input and privacy-aware telemetry.
- Quality is evidenced by tests and measurements, not by a “AAA” label.

## Architecture

| Layer | Responsibility |
|---|---|
| `src/synapse_server/rules_engine.py` | deterministic scenario rules and energy simulation |
| `src/synapse_server/service.py` | use cases, authorization and private projections |
| `src/synapse_server/repository.py` | SQLite persistence |
| `src/synapse_server/sqlalchemy_repository.py` | PostgreSQL-ready transactional persistence |
| `src/synapse_server/api.py` | FastAPI REST, WebSocket and lifecycle |
| `src/synapse_server/redis_runtime.py` | shared rate limit and cross-replica signals |
| `client/` | typed transport and offline queue |
| `magicpath/` | PARADA client component and integration adapter |

The distributed architecture is prepared for PostgreSQL and Redis. Real database/Redis cluster tests remain release gates; SQLite/fake-Redis tests are not presented as cluster proof. Production Caddy serves the PWA from `apps/web` and proxies API routes on the same HTTPS origin.

## Local development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export DATABASE_PATH="./data/synapse.sqlite3"
export CORS_ORIGINS="http://localhost:5173,http://localhost:3000"
PYTHONPATH=src uvicorn synapse_server.api:app --host 127.0.0.1 --port 8000
```

OpenAPI docs are available at `http://127.0.0.1:8000/docs`. SQLite local mode does not need PostgreSQL or Redis.

## Web / PWA client

Run `python -m http.server 5173 --directory apps/web` and open `http://localhost:5173`. Set API base to `http://localhost:8000`. In production, Caddy serves the PWA and proxies `/v1/*` and `/health*` to FastAPI on the same HTTPS origin. For a native Capacitor Android build that connects to a separate API hostname, add the exact WebView origin `https://localhost` to `CORS_ORIGINS` as well as the PWA origin. Refresh tokens stay in memory; copy the recovery key to secure storage if you need to restore a session.

Client checks:

```bash
cd client
npm install
npm run typecheck
npm test
```

Backend verification:

```bash
PYTHONPATH=src pytest -q
python tools/validate_contracts.py
```

## Current integration status

- Multiplayer backend 0.3.0 reference package: validated locally; source integration into this repository is being completed.
- Prior package verification: 116 backend tests, 91.73% branch coverage, 13 TypeScript tests. The repository contract suite adds 6 tests.
- Prior SQLite load baseline: 12 players, 420/420 successful concurrent reads, p50 66.67 ms, p95 209.46 ms, p99 280.90 ms in that run. It is a single-process SQLite measurement, not a distributed benchmark.
- PostgreSQL/Redis adapters were tested with SQLite/fakes. Real services, Docker Compose, multi-replica load and device E2E remain open gates.
- MagicPath source is available locally, but its latest multiplayer component has not been published to the MagicPath workspace; the earlier External Agent API quota was exhausted.

See [the roadmap](docs/ROADMAP.md), [game design](docs/GAME_DESIGN.md), [architecture](docs/ARCHITECTURE.md), [threat model](docs/SECURITY_THREAT_MODEL.md) and [release gates](docs/RELEASE_GATES.md).
