# PARADA — projekt rozgrywki

## Założenia
PARADA jest grą towarzyską z asymetryczną informacją i autorytatywnym prowadzeniem stanu przez serwer. Scenariusze, role, teksty i nagrody są wersjonowaną zawartością, a nie logiką zaszytą w ekranach klienta.

## Pętla rozgrywki
1. Zbiórka: gospodarz tworzy pokój i udostępnia kod.
2. Dołączanie: gracze ustawiają nazwę i potwierdzają gotowość.
3. Przydział: serwer losuje role i prywatne cele.
4. Runda: gracze wykonują dozwolone akcje zgodnie z fazą i uprawnieniami.
5. Rozstrzygnięcie: serwer waliduje akcje i publikuje nową wersję stanu.
6. Wynik: aplikacja pokazuje rezultat i wyjaśnienie rozstrzygnięcia.
7. Rewanż: host uruchamia kolejny scenariusz.

## Kontrakty uczciwej gry
- Klient nie jest źródłem prawdy o wyniku, roli, kolejności tur ani uprawnieniach.
- Prywatne dane są osobnymi projekcjami per gracz.
- Losowanie i walidacja odbywają się na serwerze.
- Każda komenda ma idempotency ID i expected_version.
- Konflikt wersji kończy się świeżą projekcją, nigdy cichym nadpisaniem.
- Zakończona gra zachowuje wersję scenariusza, na której wystartowała.

## Fazy
Docelowe fazy: `LOBBY`, `ROLE_REVEAL`, `ROUND_ACTIVE`, `RESOLUTION`, `RESULTS`, `CLOSED`. Przejścia są jawne i walidowane. Reset jest nową operacją domenową, a nie dowolnym nadpisaniem sesji.

## UX i dostępność
- Każda faza ma jeden dominujący cel i CTA.
- Sekret nie może pojawić się na ekranie wspólnym.
- Stan połączenia i zapisania ruchu jest widoczny.
- Animacja nie blokuje sterowania ani odczytu wyniku.
- Obsługujemy małe ekrany, duże fonty, ograniczoną motorykę i użytkowników z zaburzeniami rozpoznawania barw.
- Dźwięk i wibracja są dodatkiem, nie jedynym kanałem informacji.

## Zawartość
Scenariusze są paczkami danych z walidacją schematu, wersją, lokalizacjami i testami reguł. Publikacja nowej zawartości nie zmienia rozpoczętych sesji. Zawartość nie wykonuje niezaufanego kodu.

## Parametry do zatwierdzenia playtestami
Limity graczy, czas tur, warunki wygranej i punktacja wymagają testów z ludźmi. Nie wpisujemy arbitralnych liczb jako faktów projektowych.
