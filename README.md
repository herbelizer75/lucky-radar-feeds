# Lucky Radar – Feed-Sammler

Holt alle 3 Stunden per GitHub Actions die öffentlichen Gewinnspiel-RSS-Feeds aus `sources.json`
und sammelt neue Einträge in `data/`. Gewinnspiel-Feeds behalten oft nur 1–5 Tage; der Sammler
sorgt dafür, dass die wöchentliche Lucky-Radar-Recherche nichts verpasst.

- `data/items.json` – alle Einträge der letzten 21 Tage (Titel, Link, Quelle, Datum, Kurztext, `first_seen`)
- `data/status.json` – Zustand je Quelle
- `data/pages/N.txt` – dieselben Einträge als kleine Textseiten, neueste zuerst

Keine KI, keine personenbezogenen Daten, nur Python-Standardbibliothek. Lokal testen: `python collector.py`.
Quelle hinzufügen: Eintrag in `sources.json` (`name`, `url`, optional `"on": false`).
