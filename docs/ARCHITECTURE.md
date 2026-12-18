# Architektura SYNAPSE

## Zasady
- Clean Architecture: domena nie zależy od FastAPI, bazy, Redis ani UI.
- Serwer jest autorytatywny dla sesji, ról, reguł, punktacji i prywatnych danych.
- Protokół jest wersjonowany i niezależny od frameworka klienta.
- Komendy są idempotentne, a zmiany stanu kontrolowane numerem wersji.
- Adaptery infrastruktury implementują porty domeny.
- Każda granica zaufania waliduje wejście i uprawnienia.

## Docelowy monorepo
```text
apps/mobile/                 # mobilna gra
apps/web/                    # wejście przez link i panel hosta
services/game-api/           # REST, WebSocket, auth, orkiestracja
packages/game-engine/        # deterministyczne reguły i fazy
packages/protocol/           # schematy, eventy i komendy
packages/client-sdk/         # transport, reconnect i offline queue
packages/design-system/      # tokeny, komponenty, dostępność
packages/content-pipeline/   # walidacja scenariuszy
infra/                       # Compose, monitoring, rollout
docs/ tests/
```
To mapa docelowa. Folder nie jest uznawany za zaimplementowany tylko dlatego, że występuje w diagramie.

## Przepływ komendy
1. Klient tworzy stabilny `command_id`, typ, payload i `expected_version`.
2. API uwierzytelnia gracza i sprawdza jego członkostwo.
3. Warstwa aplikacyjna rozpoczyna transakcję.
4. Repozytorium serializuje mutacje agregatu sesji.
5. Domena waliduje fazę, uprawnienia, reguły i wersję.
6. Idempotency store zwraca poprzedni receipt dla ponowionej intencji.
7. Stan i receipt są zatwierdzane w jednej transakcji.
8. Event bus emituje sygnał; odbiorcy pobierają świeżą projekcję.
9. Klient uzgadnia wersję i usuwa potwierdzoną pozycję z kolejki.

## Spójność i awarie
- PostgreSQL: transakcje, blokada agregatu i unikalny klucz idempotencji.
- Redis: współdzielony limiter i sygnały fanout; nie jest źródłem prawdy.
- Pub/Sub jest nietrwały; po reconnect projekcje odświeżane są z bazy.
- Awaria wspólnego limitera kończy żądanie bezpiecznie (fail-closed).
- Kolejka offline przechowuje tylko bezpieczne komendy, bez tokenów.
- Konflikty wersji nie są automatycznie rozwiązywane przez nadpisanie.

## Stany klienta
Każdy ekran i operacja asynchroniczna musi modelować: `Idle`, `Loading`, `Success`, `Empty`, `Offline`, `Conflict` i `Error`.

## Wydajność
Budżety p95/p99 zostaną ustalone po uruchomieniu referencyjnego środowiska. Pomiar rozdziela API, DB, Redis, propagację WebSocket, renderowanie klatek i pamięć. Wynik SQLite nie jest benchmarkiem klastra.
