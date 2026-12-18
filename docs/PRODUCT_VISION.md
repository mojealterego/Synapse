# SYNAPSE — wizja produktu

## Misja
SYNAPSE to wieloosobowa gra strategiczno-symulacyjna o sterowaniu żywą siecią energii. Gracze nie klikają gotowych ruchów na planszy: projektują reguły, obserwują skutki ich działania i wspólnie próbują doprowadzić system do warunków zwycięstwa. Każdy operator ma inne możliwości, a prywatne misje tworzą dodatkowe cele osobiste.

PARADA jest mobilnym doświadczeniem tej gry: ma sprawić, że złożona symulacja jest czytelna, widowiskowa i dostępna dla grupy grającej na telefonach.

## Główna obietnica
- **Twórz:** buduj prawa opisujące zachowanie świata.
- **Przewiduj:** czytaj sieć, energię, warunki wyzwalania i cooldowny.
- **Negocjuj:** uzgadniaj priorytety i ograniczaj konflikty.
- **Uruchamiaj:** wykonuj kolejne cykle i obserwuj ewolucję sieci.
- **Osiągaj:** realizuj cel scenariusza oraz własną ukrytą misję.

## Filary produktu

1. **Czytelna złożoność:** reguły mają być zrozumiałe bez ujawniania całej strategii przeciwników.
2. **Asymetria z sensem:** sześć operatorów daje odmienne możliwości tworzenia efektów.
3. **Wspólny świat:** wszyscy widzą ten sam publiczny stan i konsekwencje działań.
4. **Prywatna motywacja:** operator i misja są widoczne wyłącznie dla właściwego gracza.
5. **Konsekwencja:** priorytety, konflikty i cooldowny deterministycznie wpływają na wynik cyklu.
6. **Multiplayer odporny na sieć:** reconnect, kolejka offline, idempotencja i konflikty wersji.
7. **Prezentacja premium:** sieć energetyczna ma być emocjonująca wizualnie, ale informacja pozostaje ważniejsza niż efekty.

## Główna pętla
Lobby → przydział operatora/misji → odczyt stanu sieci → projektowanie i modyfikacja praw → rozstrzygnięcie cyklu → aktualizacja misji/progresu → zwycięstwo lub kolejny cykl → podsumowanie i rewanż.

## Scenariusze
- HARMONY: zrównoważenie średniej energii i rozstępu między węzłami.
- SURGE: podniesienie średniej energii i utrzymanie odpowiedniej liczby wysokoenergetycznych węzłów.
- SURVIVAL: przetrwanie wymaganej liczby cykli w bezpiecznym przedziale energii.

Warunki są egzekwowane na serwerze i muszą być współdzielone jako jeden kontrakt domeny z klientem.

## Mierniki jakości
| Obszar | Miernik |
|---|---|
| Zrozumienie | czas do pierwszej poprawnie utworzonej reguły |
| Strategia | liczba sensownych zmian praw na rundę |
| Współpraca | udział graczy w projektowaniu i cyklach |
| Retencja | rewanże na sesję |
| Stabilność | udane dołączenia, reconnect i komendy |
| Uczciwość | zero ujawnionych prywatnych misji |
| Wydajność | p50/p95/p99 API, propagacja eventów, FPS, pamięć |

## Standard AAA
AAA oznacza mierzalną jakość wykonania: spójną art direction, animację przepływu energii, warstwę dźwiękową, haptykę, dostępność, bezpieczeństwo, wydajność i testy na urządzeniach. Każdy wymiar ma własny dowód odbioru; nie używamy etykiety AAA jako substytutu gotowości.
