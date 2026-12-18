# Kontrakt protokołu SYNAPSE

## Komendy HTTP

Komenda zawiera `command_id` (8–80 znaków z allowlisty), `expected_version` (co najmniej 1), `type` i zamknięty payload. Identyfikator jest stabilny przy retry; użycie tego samego ID z inną intencją powoduje konflikt. Payloady są walidowane w domenie oraz w schemacie JSON.

Komendy `ADD_RULE` mogą opcjonalnie zawierać `source_node_id` i `target_node_id`. Każdy identyfikator musi wskazywać istniejący węzeł sesji. Dla `TRANSFER_NEXT` węzły źródłowy i docelowy muszą być różne. Konflikt praw zależy od triggera, progu i wybranej pary końców; prawa kierowane do różnych części sieci mogą być wykonywane w tym samym cyklu.

## Opuszczanie pokoju

`POST /v1/sessions/{session_id}/leave` usuwa uwierzytelnionego gracza z pokoju. Operacja jest atomowa: usuwa wpis gracza, prywatny operator/misję, tokeny i receipts idempotencji; aktualizuje indeks tury, wersję sesji i ranking, jeśli mecz był już zakończony. Aktywne połączenie WebSocket jest zamykane, a pozostali uczestnicy otrzymują nowy stan. Host nie może użyć tej operacji, dopóki nie przekaże hostowania albo nie zamknie pokoju. Operacja wymaga aktywnego połączenia i nie jest kolejkowana offline.

## WebSocket

Każdy event serwera używa koperty:
- `protocol_version`: aktualnie 1.
- `event_id`: UUID unikatowy dla eventu.
- `type`: `SNAPSHOT`, `STATE`, `PONG` albo `ERROR`.
- `state_version`: monotoniczna wersja agregatu sesji; eventy kontrolne mogą używać 0.
- `data`: obiekt danych konkretnego typu.

`SNAPSHOT` i `STATE` zawierają `state` oraz `private_view) dla uwierzytelnionego gracza. `PONG` ma pusty obiekt danych. `ERROR` zawiera bezpieczne `code` i `message`. Klient ignoruje eventy o wersji niższej niż aktualnie wyświetlana.

## Błędy HTTP

Odpowiedź zawiera obiekt `error` z kodem, bezpiecznym komunikatem, `retryable`, `correlation_id` oraz opcjonalnym `details`. Identyfikator z nagłówka `X-Request-ID` jest przyjmowany tylko po walidacji długości i znaków. Błędy walidacji nie echo'ują surowych wartości przesłanych przez klienta.

## Prywatność

Publiczny stan nie zawiera mapy `private_fragments`. Misje, operatorzy i indywidualne cele są zwracane wyłącznie w projekcji konkretnego gracza. Po zakończeniu meczu można ujawnić premię punktową za misję, ale nigdy jej treść.
