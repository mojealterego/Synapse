# SYNAPSE Web / PWA

Lekki, instalowalny klient przeglądarkowy bez zewnętrznych runtime CDN. Wykorzystuje ten sam kontrakt HTTP/WS co aplikacja mobilna.

## Uruchomienie

Udostępnij katalog `apps/web` przez HTTPS lub lokalny serwer developerski. Wskaż bazowy adres API (domyślnie `http://localhost:8000`). W środowisku produkcyjnym przeglądarka dopuszcza wyłącznie HTTPS.

## Zachowanie offline i bezpieczeństwo

- Dostępny shell PWA jest cache'owany przez Service Worker; dane API nie są cache'owane.
- Token dostępu i refresh token są utrzymywane wyłącznie w pamięci karty. Nie trafiają do localStorage ani Service Worker.
- Kolejka offline przechowuje tylko command ID, typ komendy, payload i metadane retry.
- Komendy są wysyłane sekwencyjnie z aktualnym `expected_version`; po 409 klient pobiera snapshot i ponawia tę samą intencję z tym samym command ID.
- Błędy autoryzacji lub walidacji nie są automatycznie pomijane.
- Prywatny operator i misja są przechowywane oddzielnie od publicznego stanu sesji.
- Zawartość gracza trafia do DOM przez escapowanie, a nie jako niezweryfikowany HTML.

## Testy

```bash
node --test apps/web/core.test.mjs
```
