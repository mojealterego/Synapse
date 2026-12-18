# Operacje i obserwowalność

## Środowiska
- Lokalny: SQLite i lokalny limiter.
- Integracyjny: PostgreSQL + Redis, testowe sekrety i kontrolowane awarie.
- Produkcyjny: PostgreSQL, Redis, TLS reverse proxy, secret manager, backup i monitoring.

Środowisko lokalne nie jest benchmarkiem klastra.

## Sygnały
p50/p95/p99 API i zapisu komendy; propagacja eventu WebSocket; konflikty wersji; retry/reconnect; aktywne sesje; połączenia; kolejka; błędy DB/Redis; opóźnienia puli; czas odzyskiwania; na urządzeniu cold start, crash-free sessions, pamięć, CPU, FPS i bateria.

Etykiety metryk nie zawierają user_id, room_code ani session_id.

## Publikacja PWA i API

Produkcyjny Caddy obsługuje jeden publiczny origin wskazany przez `DOMAIN`. Serwuje statyczny frontend z `apps/web`, a ścieżki `/v1/*`, `/health*` i `/metrics` przekazuje do FastAPI. Dzięki temu przeglądarka używa tego samego originu dla PWA i API, bez dodatkowego hosta frontendowego.

Wymagania:
- Rekord DNS `A/AAAA` dla `DOMAIN` wskazuje serwer.
- Porty TCP 80/443 oraz UDP 443 są dostępne dla Caddy.
- `apps/web` jest zamontowane jako read-only `/srv/web`.
- Caddy automatycznie uzyskuje TLS i dodaje CSP, HSTS, blokadę ramkowania oraz bezpieczne nagłówki.
- `CORS_ORIGINS` zawiera dokładny origin gry `https://DOMAIN` i `https://localhost` dla aplikacji Capacitor. Nie używamy wildcard.
- Klient Android może korzystać z tego samego API przez HTTPS; jego WebView ma origin `https://localhost`.

## Backup i recovery
Harmonogram, retencja, szyfrowanie i właściciel kopii są jawne. Test restore jest obowiązkowy; sukces pg_dump nie dowodzi możliwości odtworzenia. Po restore sprawdzamy liczby sesji, graczy, receipts i integralność relacji. RPO/RTO zapisujemy po ćwiczeniu.

## Reakcja na incydent
1. Ogranicz wpływ feature flagą lub odcięciem wadliwej ścieżki.
2. Zabezpiecz logi bez sekretów i ustal zakres.
3. Przywróć usługę lub wykonaj rollback do zweryfikowanego artefaktu.
4. Zweryfikuj prywatność sesji i integralność transakcji.
5. Opublikuj postmortem z przyczyną źródłową i testem regresyjnym.

## Odtwarzanie PostgreSQL

`python scripts/restore_postgres.py /var/backups/synapse/synapse-pg-YYYYMMDDTHHMMSS.ffffffZ.dump --confirm` odtwarza archiwum wyłącznie do pustej bazy. Przed uruchomieniem ustaw `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` i `PGPASSWORD` przez secret manager lub chronione środowisko. Narzędzie odmawia pracy na bazie z istniejącymi tabelami, sprawdza listę archiwum przez `pg_restore --list`, odtwarza w jednej transakcji i weryfikuje liczbę wierszy w `sessions`, `players` oraz `idempotency`. Próbny restore do izolowanej bazy i pomiar RPO/RTO pozostają obowiązkowym ćwiczeniem przed produkcją.

## Retencja sesji

`SESSION_RETENTION_DAYS` domyślnie wynosi 30 dni (dopuszczalny zakres 7–365). Usuwane są całe sesje, których `updated_at` jest starsze niż cutoff; klucze obce kaskadowo usuwają rekordy graczy i receiptów idempotencji. Usługa `synapse-retention` wykonuje kontrolę co 24 godziny. Aktywna, ale nieużywana sesja także wygasa po okresie retencji; użytkownik musi rozpocząć nowy pokój. Retencja sesji nie jest tym samym co retencja backupów.
