# Bramy jakości i definicja wydania

## Gate A — źródła
- Czysty checkout instaluje się bez plików lokalnych i sekretów.
- Runtime jest w repo lub pobierany z jawnie przypiętego źródła.
- Lockfile i wersje narzędzi są kontrolowane.
- Licencje zależności i zasoby wizualne mają udokumentowane pochodzenie.

## Gate B — logika
- Każde przejście faz ma test pozytywny i negatywny.
- Testy obejmują równoległe żądania, retry, duplikaty, stare wersje i błędne payloady.
- Krytyczne niezmienniki mają testy właściwości.
- Nie ma nieobsłużonych wyjątków ani stanów UI bez reprezentacji.

## Gate C — bezpieczeństwo
- Próby dostępu do cudzej sesji i prywatnej projekcji są odrzucane.
- Tokeny, sekrety i misje nie trafiają do logów/event bus.
- Rate limits, limity rozmiaru, walidacja i ochrona przed replay są aktywne.
- Sekrety pochodzą z secret managera/środowiska, nigdy z repo.
- Zależności i obrazy mają skanowanie oraz przypięte wersje.

## Gate D — multiplayer
- Rzeczywisty PostgreSQL i Redis, nie tylko fake.
- Minimum dwie repliki API, konkurencyjne komendy i reconnect.
- Utrata Pub/Sub nie niszczy źródła prawdy.
- Testy opóźnień, timeoutów, resetu połączeń i offline.

## Gate E — UX i urządzenia
- Android/iOS na urządzeniach fizycznych i różnych ekranach.
- Brak krytycznych crash/ANR.
- Pomiar p95/p99, pamięci, klatek, baterii i cold start.
- Skalowanie tekstu, kontrast, semantyka i alternatywy dla dźwięku/koloru.

## Gate F — operacje
- Backup odtworzony w izolowanym środowisku.
- Monitoring, alerty, runbook, feature flags i rollback.
- Canary/staged rollout i kryteria automatycznego zatrzymania.
- Weryfikacja uprawnień, retencji i usuwania danych.

Nie podajemy statusu „AAA ready” bez przejścia wszystkich bram.
