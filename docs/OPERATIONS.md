# Operacje i obserwowalność

## Środowiska
- Lokalny: SQLite i lokalny limiter.
- Integracyjny: PostgreSQL + Redis, testowe sekrety i kontrolowane awarie.
- Produkcyjny: PostgreSQL, Redis, TLS reverse proxy, secret manager, backup i monitoring.

Środowisko lokalne nie jest benchmarkiem klastra.

## Sygnały
p50/p95/p99 API i zapisu komendy; propagacja eventu WebSocket; konflikty wersji; retry/reconnect; aktywne sesje; połączenia; kolejka; błędy DB/Redis; opóźnienia puli; czas odzyskiwania; na urządzeniu cold start, crash-free sessions, pamięć, CPU, FPS i bateria.

Etykiety metryk nie zawierają user_id, room_code ani session_id.

## Backup i recovery
Harmonogram, retencja, szyfrowanie i właściciel kopii są jawne. Test restore jest obowiązkowy; sukces pg_dump nie dowodzi możliwości odtworzenia. Po restore sprawdzamy liczby sesji, graczy, receipts i integralność relacji. RPO/RTO zapisujemy po ćwiczeniu.

## Reakcja na incydent
1. Ogranicz wpływ feature flagą lub odcięciem wadliwej ścieżki.
2. Zabezpiecz logi bez sekretów i ustal zakres.
3. Przywróć usługę lub wykonaj rollback do zweryfikowanego artefaktu.
4. Zweryfikuj prywatność sesji i integralność transakcji.
5. Opublikuj postmortem z przyczyną źródłową i testem regresyjnym.
