# SYNAPSE

**SYNAPSE is the real-time multiplayer game platform behind PARADA** — a mobile-first social deduction and party-game experience designed for fast onboarding, expressive presentation, low-friction sessions and resilient online play.

> Product direction: build a game people immediately understand, remember after one round, and want to bring to the next gathering. AAA quality here means reliable systems, outstanding game feel, distinctive art direction, accessible UX and measurable release quality — not inflated feature lists.

## Product pillars

- **Instant play:** create a room, share a short code, join and start without account friction.
- **Social tension:** asymmetric roles, private objectives, public actions, readable consequences and fair rules.
- **Responsive multiplayer:** authoritative server state, versioned commands, WebSocket updates and conflict-safe retries.
- **Resilient sessions:** reconnect, recovery, offline command queue and explicit synchronization states.
- **Premium presentation:** a coherent visual language, animation and sound direction, localization and accessibility.
- **Trust by design:** server-side authorization, private player projections, redacted logs, rate limits and data minimization.

## Repository map

The repository is being established as a modular product monorepo:

| Area | Responsibility |
|---|---|
| `apps/mobile` | Android/iOS game shell and presentation |
| `apps/web` | Web companion and room entry |
| `services/game-api` | Authoritative sessions, commands and identity |
| `packages/game-engine` | Deterministic rules, phases, scoring and validation |
| `packages/protocol` | Versioned API/WebSocket contracts |
| `packages/client-sdk` | Typed transport, reconnect and offline queue |
| `packages/design-system` | Tokens, components, accessibility and motion |
| `docs` | Product, game design, architecture, operations and decisions |
| `tests` | Unit, integration, contract, security and end-to-end suites |

The existing multiplayer backend 0.3.0 and MagicPath client are the implementation baseline for this repository. Their published status must be distinguished from local artifacts: a release package is not considered integrated until its source, tests and checks are committed here.

## Quality gates

Every change is expected to preserve:

1. Deterministic and server-authoritative game rules.
2. Authentication and authorization at every state-changing boundary.
3. Idempotent commands with optimistic version checks.
4. Privacy-safe player projections; one player must never receive another player's hidden information.
5. Explicit UI states: `Idle`, `Loading`, `Success`, `Empty`, `Offline`, `Conflict` and `Error`.
6. Tests for critical logic and regression cases.
7. Secret-free logs, reproducible builds and dependency/security checks.

## Local development

The first committed backend package will define the supported Python runtime and exact commands. Until then, do not infer that a deployment is production-ready from documentation alone. See [the implementation roadmap](docs/ROADMAP.md) and [the release gates](docs/RELEASE_GATES.md).

## Current status

- Repository baseline: being established on `main`.
- Multiplayer backend reference: 0.3.0, with SQLite/local test mode and PostgreSQL/Redis adapters prepared.
- External runtime verification: real PostgreSQL, Redis, Docker Compose, multi-replica E2E and physical-device E2E remain separate release gates.
- MagicPath publication: the client source is not considered deployed merely because a local build passes.

## Engineering principle

**Build the smallest complete vertical slice, prove it, then expand.** No fake completion badges, silent fallbacks, hidden state leaks or unchecked auto-merges.
