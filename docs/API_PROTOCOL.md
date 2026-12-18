# Kontrakt protokołu multiplayer

## Zasada
Transport REST/WebSocket jest szczegółem implementacji. Komendy i eventy mają stabilny schemat oraz wersję protokołu. Nie dodajemy prywatnych pól do wspólnych eventów.

## Komenda
Każda mutująca komenda zawiera:
- `protocol_version`: wersja kontraktu.
- `command_id`: stabilny, nieprzezroczysty identyfikator operacji; kompatybilny z backendem 0.3.0 ciąg 8–80 znaków z alfabetu `A-Z a-z 0-9 . _ : -`. Retry tej samej intencji zachowuje identyfikator.
- `expected_version`: wersja stanu znana klientowi (co najmniej 1).
- `type`: typ komendy z allowlisty.
- `payload`: obiekt o osobnym schemacie dla typu komendy.

Serwer oblicza fingerprint kanonicznego typu i payloadu. Ten sam identyfikator z innym fingerprintem jest konfliktem. Nowa intencja wymaga nowego identyfikatora.

## Payloady
- `ADD_RULE`: `name`, `trigger`, `effect`; opcjonalnie `threshold`, `magnitude`, `priority`, `cooldown`.
- `TOGGLE_RULE`, `DELETE_RULE`: dokładnie `rule_id`.
- `ADD_NODE`, `RUN_CYCLE`, `CLOSE_SESSION`: pusty obiekt.
- `TRANSFER_HOST`: dokładnie `player_id`.
- `RESET_SCENARIO`: opcjonalnie `scenario_id` z allowlisty scenariuszy.

Schematy są zamknięte: nieznane pola są odrzucane. Ograniczenia wartości są zapisane w `contracts/command-envelope.schema.json`.

## Odpowiedź i konflikty
Odpowiedź rozróżnia: nową komendę, poprzedni receipt, konflikt wersji, brak uprawnień, niedozwolony stan, walidację i niedostępność zależności. Konflikt wersji zawiera aktualną bezpieczną projekcję dla zalogowanego gracza. Nie zwracamy surowego obiektu domenowego.

## Eventy WebSocket
Event ma `protocol_version`, `event_id`, `type` i monotoniczną `state_version`. Snapshot jest projekcją dla konkretnego gracza. Event fanout nie zawiera tokenu ani danych prywatnych. Klient wykrywa lukę w wersjach i pobiera snapshot. Po reconnect klient uwierzytelnia się ponownie; tokeny nie są publikowane w kanałach Redis.

## Błędy
Błąd ma stabilny `code`, bezpieczny `message`, `retryable` i identyfikator korelacyjny. Szczegóły infrastruktury nie trafiają do odpowiedzi publicznej.

## Ewolucja
Zmiana kompatybilna dodaje opcjonalne pole z domyślną semantyką. Zmiana niekompatybilna wymaga nowej wersji protokołu i okresu współistnienia klientów. Serwer odrzuca nieobsługiwane wersje jawnie.
