# SYNAPSE / PARADA — projekt rozgrywki

## Gatunek i fantazja
Wieloosobowa gra strategiczno-symulacyjna. Grupa graczy otrzymuje wspólny, niestabilny świat składający się z węzłów energetycznych. Każdy gracz ma operatora z ograniczonym zestawem efektów i własną misję. Gracze piszą prawa, które uruchamiają się przy określonych warunkach, a następnie obserwują, jak system zmienia się w kolejnych cyklach.

## Model świata
- Węzły przechowują energię w zakresie 0–100.
- Sieć rozpoczyna się od pięciu węzłów: ŹRÓDŁO, WĘZEŁ A, WĘZEŁ B, PAMIĘĆ i RDZEŃ.
- Pamięć przechowuje poprzedni stan energii i jest wykorzystywana przez efekt RESTORE_MEMORY.
- Gracze współdzielą publiczny stan, prawa i historię zdarzeń.
- Serwer autorytatywnie wyznacza kolejność, efekty, konflikty i wynik scenariusza.

## Prawa
Każde prawo ma nazwę, trigger, effect, threshold, magnitude, priority, cooldown, autora, stan aktywności i ostatni cykl wykonania. Może jawnie wskazywać węzeł źródłowy i docelowy; pominięte pola pozostawiają wybór automatycznemu mapowaniu silnika.

**Triggery:** ALWAYS, ENERGY_ABOVE, ENERGY_BELOW, NODE_CHANGED.

**Efekty:** BOOST_TARGET, TRANSFER_NEXT, DRAIN_SOURCE, INVERT_SOURCE, RESTORE_MEMORY, SPREAD.

Konflikt powstaje dla praw o tym samym triggerze, progu i tej samej parze węzłów źródłowego/docelowego. Reguły skierowane do różnych części sieci mogą wykonać się w jednym cyklu. W obrębie konfliktu wygrywa najwyższy priorytet, a remis rozstrzyga niższe ID. Kolejność wykonywania zwycięskich reguł również jest deterministyczna. Cooldown i limity są egzekwowane po stronie backendu.

## Sześciu operatorów
- CAUSE — BOOST_TARGET, DRAIN_SOURCE.
- FLOW — TRANSFER_NEXT, SPREAD.
- TIME — RESTORE_MEMORY; wymaga cooldownu co najmniej 1.
- FORM — INVERT_SOURCE.
- MEMORY — RESTORE_MEMORY, DRAIN_SOURCE; trigger NODE_CHANGED.
- EXCEPTION — INVERT_SOURCE, SPREAD, DRAIN_SOURCE.

Serwer odrzuca efekt spoza zestawu operatora; UI nie jest granicą bezpieczeństwa.

## Prywatne misje
Gracz otrzymuje misję typu NODE_ENERGY: określony węzeł ma osiągnąć co najmniej lub co najwyżej zadany próg. Misja ma prywatny stan ukończenia i wynik osobisty. Nie zakładamy, że misje są antagonistyczne ani że istnieje ranking graczy, dopóki reguły punktacji tego nie definiują.

## Scenariusze i warunki zwycięstwa

| Scenariusz | Warunek | Limit cykli |
|---|---|---:|
| HARMONY | średnia 45–60, rozstęp energii maks. 24 | 10 |
| SURGE | średnia co najmniej 70 i 3 węzły z energią co najmniej 65 | 12 |
| SURVIVAL | po min. 8 cyklach wszystkie węzły w zakresie 25–80 | 10 |

## Pętla
1. Host zakłada pokój i wybiera scenariusz.
2. Gracze dołączają i otrzymują prywatne fragmenty.
3. Gracze analizują sieć, misje i dostępne efekty operatorów.
4. Uprawnieni gracze dodają prawa; autor lub host może je przełączać i usuwać.
5. Aktywny gracz albo host uruchamia cykl.
6. Silnik wylicza triggery, cooldowny, konflikty i skutki.
7. Każdy gracz otrzymuje aktualny publiczny stan oraz własną prywatną projekcję.
8. Gra kończy się osiągnięciem celu albo wyczerpaniem limitu cykli.

## Limity i reguły
Aktualny silnik egzekwuje limit 24 praw i 8 węzłów oraz nazwy praw o długości do 48 znaków. Limity powinny być konfiguracją scenariusza w kolejnych wersjach, nie kopiowanymi stałymi w UI.

## Projekt UX
- Sieć energetyczna jest centralnym elementem ekranu rozgrywki.
- Każdy węzeł pokazuje nazwę, energię, zmianę względem poprzedniego cyklu i relacje.
- Kreator praw wyjaśnia trigger, efekt, próg, siłę, priorytet, cooldown oraz opcjonalne węzły źródłowy i docelowy.
- Konflikt praw pokazuje dlaczego konkretna reguła wygrała.
- Prywatny operator i misja mają osobny ekran / warstwę, z ochroną przed przypadkowym pokazaniem na ekranie wspólnym.
- Użytkownik widzi, czy jego komenda została zatwierdzona, jest w kolejce, ma konflikt czy błąd.
- Animacja przepływu energii musi mieć równoważną reprezentację statyczną i obsługę reduced motion.

## Zasady uczciwości
Klient nie wylicza autorytatywnie wyniku. Nie wolno mu samodzielnie przesuwać tury, podbijać energii, zmieniać operatora ani oznaczać misji jako ukończonej. Wszystkie akcje przechodzą przez serwer.
