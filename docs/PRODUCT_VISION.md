# SYNAPSE — wizja produktu

## Misja
SYNAPSE ma zamienić zwykłe spotkanie w pamiętne wydarzenie społeczne. PARADA jest pierwszą grą referencyjną: mobilną grą imprezową z ukrytymi informacjami, asymetrycznymi rolami, krótkimi rundami i decyzjami, które tworzą rozmowę przy stole. Budujemy kompletne doświadczenie: od pierwszego zaproszenia, przez napięcie rundy, po rewanż.

## Odbiorcy i sytuacje
- Grupy znajomych spotykające się na żywo.
- Imprezy i wydarzenia, na których uczestnicy dołączają z własnych telefonów.
- Gracze casualowi, którzy nie chcą czytać długich instrukcji.
- Gospodarz sesji, który potrzebuje kontroli i czytelnego przebiegu gry.

## Główna obietnica
1. Gospodarz tworzy pokój.
2. Uczestnicy dołączają kodem lub linkiem.
3. Każdy otrzymuje własny widok, rolę i prywatny cel.
4. Serwer prowadzi rozgrywkę i egzekwuje reguły.
5. Aplikacja wyjaśnia wynik, a grupa może natychmiast zagrać ponownie.

## Zasady produktu
- Bez rejestracji przed pierwszą grą.
- Reguły proste do rozpoczęcia, z głębią wynikającą z interakcji graczy.
- Brak płatnych przewag psujących uczciwość.
- Prywatny sekret gracza widoczny wyłącznie dla niego i uprawnionego serwera.
- Rozgrywka odporna na chwilową utratę łączności.
- Jasne stany: zapisano, oczekuje, offline, konflikt lub błąd.

## Wskaźniki
| Obszar | Miernik |
|---|---|
| Aktywacja | czas od otwarcia aplikacji do dołączenia do pokoju |
| Pierwsza wartość | odsetek pokoi, które rozpoczęły rundę |
| Zrozumiałość | odsetek graczy kończących pierwszą rundę bez pomocy |
| Retencja | rewanże na pokój |
| Stabilność | udane dołączenia, reconnect i komendy |
| Sprawiedliwość | naruszenia prywatnych projekcji — cel zero |
| Wydajność | p50/p95/p99 API i czas propagacji stanu |

Metryki są zagregowane. Nie zbieramy treści prywatnych misji jako telemetrii.

## Standard AAA
AAA oznacza mierzalną jakość wykonania: spójną art direction, płynne animacje, dopracowany dźwięk/haptykę, dostępność, bezpieczeństwo, wydajność i testy na urządzeniach. Każdy wymiar ma własny dowód odbioru.
