# Model zagrożeń

## Aktywa
Tokeny, tożsamość gracza, członkostwo w pokoju, prywatna rola/misja, integralność stanu i wyniku, dostępność sesji, telemetria oraz backup.

## Granice zaufania
1. Urządzenie → HTTPS/WSS.
2. API → uwierzytelnienie i autoryzacja sesji.
3. Warstwa aplikacyjna → domena gry.
4. Domena → repozytorium transakcyjne.
5. API → Redis Pub/Sub.
6. Pipeline → artefakt instalacyjny.

Każde wejście z klienta, Redis, pliku zawartości i zewnętrznego systemu jest niezaufane.

## Zagrożenia i kontrolki
| Zagrożenie | Kontrola |
|---|---|
| IDOR / dostęp do cudzej sesji | autoryzacja każdego żądania i projekcja per gracz |
| Ujawnienie roli | oddzielne DTO, testy REST/WS, brak sekretów w logach |
| Replay/podwójna komenda | command_id, fingerprint, trwały receipt |
| Race condition | transakcja, lock agregatu, expected_version |
| Nadużycie API | rate limiter, limity payloadu/połączeń, timeout |
| Kradzież refresh tokenu | przechowywanie skrótu, rotacja, unieważnienie |
| Injection w treści | walidacja, escaping, brak wykonywalnego contentu |
| Sekrety w buildzie | .gitignore, skan repo, blokada CI |
| Redis jako źródło prawdy | tylko sygnały, odczyt stanu z DB |
| Supply-chain | lockfile, skan zależności, przypięte akcje |

## Logowanie
Logi zawierają korelację, trasę, typ błędu i czas. Nie zawierają bearer/refresh tokenów, prywatnych payloadów, sekretów ani pełnych danych osobowych. Etykiety metryk nie zawierają identyfikatorów graczy/sesji.

## Testy Blue Team
BOLA/IDOR między graczami; modyfikacja session/player/command IDs; ponowienie command_id z innym fingerprintem; replay tokenu po rotacji; zalew połączeniami; duże payloady; injection w nick i nazwę pokoju; utrata Redis/DB/procesu/sieci podczas komendy; wyścigi na tej samej wersji.

Symulacje nie zastępują testów na realnym PostgreSQL/Redis, urządzeniach ani przeglądu konfiguracji wdrożenia. Braki muszą być jawne w raporcie wydania.
