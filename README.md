# Lucky Radar – Feed-Sammler

Holt alle 3 Stunden per GitHub Actions die öffentlichen Gewinnspiel-RSS-Feeds aus `sources.json`
und sammelt neue Einträge in `data/`. Gewinnspiel-Feeds behalten oft nur 1–5 Tage; der Sammler
sorgt dafür, dass die wöchentliche Lucky-Radar-Recherche nichts verpasst.

- `data/items.json` – alle Einträge der letzten 21 Tage (Titel, Link, Quelle, Datum, Kurztext, `first_seen`)
- `data/candidates.json` – nur die Einträge, die den Vorfilter bestehen, ohne Dubletten (das liest die Wochenrecherche)
- `data/status.json` – Zustand je Quelle und Vorfilter-Statistik
- `data/pages/N.txt` – die Kandidaten als kleine Textseiten, neueste zuerst

Keine KI, keine personenbezogenen Daten, nur Python-Standardbibliothek. Lokal testen: `python collector.py`.
Quelle hinzufügen: Eintrag in `sources.json` (`name`, `url`, optional `"on": false`).

## Vorfilter (`prefilter.py`, ohne KI, bewusst vorsichtig)

- Frist aus Titel/Kurztext erkennen (`deadline`); abgelaufene aussortieren
- aussortieren: „nur Kunden/Mitglieder“, „nur Österreich/Schweiz“, Kauf/Kassenbon/Aktionscode, Lotterie/Hotline,
  Diskussionsbeiträge (Titel endet auf „?“), bei gemischten Feeds Beiträge ohne Gewinnspiel-Bezug
- aussortiert außerdem: Konto/Registrierung/App-Pflicht, Teilnahme über Social Media (Instagram, Facebook, TikTok …)
- nur markieren (`flags`): newsletter, regional
- Dubletten über alle Quellen zusammenfassen (`dup_of`, beim Original `also`)

Aussortierte Einträge bleiben mit Grund (`excluded`) in `items.json`. Tests: `python -m unittest test_prefilter`.
