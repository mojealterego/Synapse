# Inwentarz implementacji

## Referencyjne wydanie multiplayer 0.3.0
Dostępny w bieżącym środowisku pakiet źródłowy SYNAPSE 0.3.0 zawiera 85 pozycji archiwum i obejmuje:
- FastAPI, REST i WebSocket.
- SQLite oraz adapter SQLAlchemy dla SQLite/PostgreSQL.
- Idempotency receipts, fingerprint payloadu i blokowanie agregatu w PostgreSQL.
- Redis rate limiter przez Lua i Pub/Sub dla sygnałów stanu/disconnect.
- Rotację refresh tokenów, uprawnienia host/player i prywatne projekcje.
- Klienta TypeScript, reconnect i trwałą kolejkę offline.
- Dockerfile, Compose, Caddy, preflight, migrację SQLite→PostgreSQL i backup.
- Testy backendu, klienta, API, repozytorium, bezpieczeństwa, migracji i adapterów.

## Dowody wcześniejszej walidacji pakietu
- 116/116 testów backendu.
- 91,73% branch coverage backendu.
- 13/13 testów klienta TypeScript.
- Typecheck/build klienta, smoke Uvicorn/ASGI, OpenAPI i preflight.
- Test SQLite single-process: 12 graczy, 420/420 odczytów HTTP 200; p50 66,67 ms, p95 209,46 ms, p99 280,90 ms w tamtym przebiegu.

## Ograniczenia
Nie obejmowało to rzeczywistego PostgreSQL/Redis, Docker Compose, multi-replica E2E, publicznego wdrożenia ani E2E na fizycznym Androidzie/iOS. Wynik SQLite nie jest benchmarkiem klastra.

## Status integracji z tym repo
Dokument opisuje pakiet referencyjny, a nie zawartość aktualnego repozytorium. Kod wydania 0.3.0 nie został jeszcze przeniesiony tutaj. Etap 0.4 roadmapy pozostaje otwarty do czasu importu, testów z czystego checkoutu i potwierdzenia hashy artefaktów.
