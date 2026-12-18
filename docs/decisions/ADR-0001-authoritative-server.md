# ADR-0001: Autorytatywny serwer rozgrywki

- Status: zaakceptowane
- Data: 2026-12-18

## Kontekst
Klient mobilny może działać offline, być zmodyfikowany lub wysyłać konkurencyjne żądania. Nie może być źródłem prawdy dla ról, punktacji, kolejności tur i sekretów.

## Decyzja
Serwer jest autorytatywny. Klient wysyła wersjonowane komendy. Serwer uwierzytelnia i autoryzuje gracza, waliduje reguły, zatwierdza transakcję i publikuje bezpieczną projekcję. Klient może przewidywać prezentację, ale musi uzgodnić ją z odpowiedzią serwera.

## Konsekwencje
- Większa złożoność backendu i protokołu.
- Spójność między graczami i ochrona prywatnych danych.
- Offline oznacza kolejkowanie intencji, a nie lokalne zatwierdzanie wyniku.
- Konflikty są jawne, a operacje muszą być idempotentne.
