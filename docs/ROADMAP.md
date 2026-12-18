# Roadmap SYNAPSE

Status `DONE` wymaga artefaktu w repozytorium i dowodu testowego; sama specyfikacja nie zamyka punktu.

## Etap 0 — repozytorium
- [x] 0.1 Utworzyć repozytorium i opis produktu.
- [x] 0.2 Ustanowić kontrakty produktu, architektury, gry, bezpieczeństwa i odbioru.
- [x] 0.3 Dodać pipeline kontroli kontraktów i repozytorium.
- [ ] 0.4 Wprowadzić pełne źródła backendu 0.3.0 wraz z testami.
- [ ] 0.5 Wprowadzić klienta TypeScript, kolejkę offline i komponent MagicPath.
- [ ] 0.6 Zweryfikować instalację, testy i build z czystego checkoutu.

## Etap 1 — domena i kontrakty
- [ ] 1.1 Ujednolicić model sesji, gracza, fazy, roli i prywatnej projekcji.
- [ ] 1.2 Zdefiniować wersjonowane schematy komend, eventów i błędów.
- [ ] 1.3 Pokryć przejścia faz tabelą stanów i testami właściwości.
- [ ] 1.4 Udowodnić izolację danych prywatnych dla REST, WS, logów i telemetrii.
- [ ] 1.5 Dodać testy współbieżności, idempotencji i reconnect.

## Etap 2 — multiplayer produkcyjny
- [ ] 2.1 Uruchomić prawdziwy PostgreSQL i Redis w środowisku integracyjnym.
- [ ] 2.2 Wykonać testy wielu replik API, blokad i fanout.
- [ ] 2.3 Przeprowadzić test awarii Redis, DB, WebSocket i restartu procesu.
- [ ] 2.4 Wykonać backup i restore na izolowanej bazie; zmierzyć RPO/RTO.
- [ ] 2.5 Ustalić limity pokoi, graczy, payloadów i połączeń na podstawie obciążenia.

## Etap 3 — kompletna gra
- [ ] 3.1 Zamknąć specyfikację scenariuszy na podstawie playtestów.
- [ ] 3.2 Zbudować tworzenie pokoju, dołączanie i odzyskiwanie sesji.
- [ ] 3.3 Zbudować lobby, gotowość, role i bezpieczny reveal.
- [ ] 3.4 Zaimplementować fazy, akcje, rozstrzygnięcia i wyniki.
- [ ] 3.5 Dodać onboarding, tutorial, dostępność i lokalizację.
- [ ] 3.6 Dodać telemetrię zgodną z minimalizacją danych.

## Etap 4 — prezentacja AAA
- [ ] 4.1 Zatwierdzić art bible, typografię, kolor, ilustracje i motion language.
- [ ] 4.2 Przygotować stany ekranów i komponenty design system.
- [ ] 4.3 Zaimplementować animacje, audio, haptykę i reduced-motion.
- [ ] 4.4 Wykonać profiling na urządzeniach: klatki, pamięć, CPU, bateria.
- [ ] 4.5 Przeprowadzić testy czytelności i użyteczności.

## Etap 5 — release
- [ ] 5.1 Zbudować podpisane Android/iOS z powtarzalnego pipeline.
- [ ] 5.2 Wykonać E2E na fizycznych urządzeniach i słabych sieciach.
- [ ] 5.3 Przejść security/privacy review i test odtworzenia kopii.
- [ ] 5.4 Przygotować rollout etapowy, feature flags, monitoring i rollback.
- [ ] 5.5 Zamknąć checklistę i opublikować changelog.

Nie przeskakujemy do publikacji, dopóki etapy 0–2 nie mają dowodów. Grafika może rozwijać się równolegle, ale nie zastępuje kompletnej pętli rozgrywki.
