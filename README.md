# Lucky Radar – Feed-Sammler

Holt alle 3 Stunden per GitHub Actions die öffentlichen Gewinnspiel-RSS-Feeds aus `sources.json`
und sammelt neue Einträge in `data/`. Gewinnspiel-Feeds behalten oft nur 1–5 Tage; der Sammler
sorgt dafür, dass die wöchentliche Lucky-Radar-Recherche nichts verpasst.

- `data/items.json` – alle Einträge der letzten 21 Tage (Titel, Link, Quelle, Datum, Kurztext, `first_seen`)
- `data/candidates.json` – nur die Einträge, die den Vorfilter bestehen, ohne Dubletten (das liest die Wochenrecherche)
- `data/status.json` – Zustand je Quelle und Vorfilter-Statistik
- `data/pages/N.txt` – die Kandidaten als kleine Textseiten, neueste zuerst
- `data/cards.json` – Steckbrief je Kandidat mit Urteil `ok` / `unklar` / `raus` / `offen` (das liest die tägliche Recherche)
- `data/details.json` – Zwischenspeicher der Vorprüfung (jede Aktion wird nur einmal geprüft)
- `data/orgs.json` – Gedächtnis je Veranstalter-Domain (gesehen, ok, raus mit Gründen)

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

## Vorprüfung (`enrich.py`, ohne KI)

Für jeden Kandidaten genau einmal: Detailseite der Fundstelle lesen (bei gewinnspielchecker.de die strukturierten
Angaben „Auf einen Blick“), dem Link zur Aktion folgen, die Teilnahmebedingungen lesen. Feste Regeln suchen in
Bedingungen > Aktionsseite > Fundstelle nach Konto/Registrierung, Social Media, Kauf, Wohnsitz DE/AT/CH, Frist,
„beendet“, Newsletter-/Telefonpflicht, Datenweitergabe, Impressum, Datenschutz – jeweils mit dem belegenden Satz.
Verneinungen („keine Registrierung erforderlich“), bedingte Klauseln („im Falle eines Facebook-Gewinnspiels …“) und
Teilen-Knöpfe zählen nicht. Harte Ausschlüsse nur mit Beleg aus Bedingungen oder Aktionsseite; ein Verdacht nur aus
der Fundstelle führt zu `unklar`. Höchstens 300 neue Prüfungen bzw. 14 Minuten je Lauf, 6 parallel, 1 s Abstand je Host.
Es werden nur öffentliche Seiten gelesen (GET), nie etwas ausgefüllt oder abgeschickt. Tests: `python -m unittest test_enrich`.

## Veranstalter-Beobachtung (`watch.py`)

Je Lauf werden bis zu 12 bewährte Veranstalter (Veranstalter-Gedächtnis: mindestens 3 unauffällige, keine ausgeschlossene Aktion) besucht, der
am längsten nicht besuchte zuerst (`data/watch.json`). Als Übersichtsseite dient der Elternpfad früherer Aktionsseiten, sofern er nach
Gewinnspiel aussieht, sonst `/gewinnspiele/` und `/gewinnspiel/`. Links desselben Veranstalters mit Gewinnspiel-Wort im Pfad werden als Quelle
„Veranstalter-Beobachtung“ aufgenommen (höchstens 4 neue je Veranstalter) und durchlaufen Vorfilter und Vorprüfung wie Feed-Einträge.

## Datenschema-Version

`data/cards.json` und `data/status.json` tragen `schema` (aktuell 1, Konstante `enrich.SCHEMA`). `to_comps.py` kennt die höchste Version,
die es versteht (`SUPPORTED_SCHEMA`); ist `cards.json` neuer, bricht `prepare` mit Exit-Code 2 und einer JSON-Zeile `{"fehler": "schema", …}` ab
und trägt nichts ein. Die Cloud-Aufgabe holt `to_comps.py` bei jedem Lauf frisch aus diesem Repository. Wer ein Feld entfernt oder
umdeutet, erhöht `SCHEMA` und passt `to_comps.py` im selben Commit an; `test_to_comps.SchemaVertrag` prüft, dass Sammler und Skript zusammenpassen.

## Regelwerk (`rules.json`, `rules_corpus.json`)

Alle Muster der Vorprüfung (Konto, Social Media, Kauf, Wohnsitz, beendet, Newsletter, Telefon …, dazu Kategorien) stehen in
`rules.json`; `skip` nennt je Regel Satzmuster, die nie zählen (nur aus echten Fehltreffern). `rules_corpus.json` sammelt echte
Belegsätze: `match` muss die Regel treffen, `nomatch` darf sie nicht treffen. `python -m unittest test_rules` prüft beides.

Bei einem falschen Urteil: Satz mit `python rules_check.py add REGEL nomatch "Satz"` eintragen (Test schlägt fehl), dann Muster oder
`skip` in `rules.json` ändern, `python -m unittest test_prefilter test_enrich test_rules` und `python rules_check.py impact` ansehen.

## Übertragung ins Dashboard (`to_comps.py`)

Läuft in der täglichen Cloud-Recherche: `prepare` wandelt neue Steckbriefe in Dashboard-Einträge um (ohne Netz, ohne
Profil), `finish` arbeitet die Ortsprüfung des Hilfsagenten ein und erzeugt die Schreibaufträge (je 50 Dokumente).

Jede `writes_N.json` enthält die Aufträge zweimal: `writes` (ArtifactData batch) und `files` (`db_write_files`, Pfad
`comps/<id>`, absoluter `file_path` unter `--out`). Mit `finish --versions versions.json` (`{"<id>": <version>}`) entstehen
zusätzlich `pflege_N.json` mit `ops` für `db_write`, die abgelaufene Einträge auf `active: "nein"` setzen. In der
Cloud-Session muss `--out` unter `/home/user` liegen, sonst lehnt `db_write_files` die Dateien ab.

`summary.json` → `seen` ist die fertige Liste für `config/feedstate.seen`: je Link ein 12-stelliges Kürzel (SHA-1),
bereinigt um Links, die der Sammler nicht mehr liefert, höchstens `SEEN_LIMIT` Einträge. Alte Listen mit ganzen
Adressen werden beim ersten Lauf umgestellt.

Wertgrenze: Der Hilfsagent der Ortsprüfung schätzt je Aktion `wert` (größter Einzelpreis in Euro, sonst `null`).
`finish` verwirft Aktionen, deren höchster bekannter Wert unter `minValue` (Einstellung, Standard 100 €, 0 = aus) liegt.
Ohne Wert bleibt die Aktion erhalten.


## Marken-Beobachtung und Gewinnwert

- `brands.json`: Übersichtsseiten großer Händler (REWE, EDEKA, Lidl, Kaufland, Netto, Globus). Der Sammler liest sie bei jedem Lauf (nur GET) und nimmt neue Aktionen wie Feed-Einträge auf. Neue Marken: Seite prüfen (`watch.entries` muss Treffer liefern), Eintrag ergänzen.
- Gewinnwert (`value`) kommt zusätzlich aus Aktions-/Bedingungstext (`enrich.money_page`, nur im Zusammenhang mit „Wert“/„Hauptgewinn“/„Gesamtwert“).
- Einstellung `accountWorth` (Dashboard, Standard 1000 €): `to_comps` behält Aktionen, deren einziger Ausschlussgrund „Konto nötig“ ist, ab diesem Gewinnwert als „Selbst prüfen“ (`to_comps.account_worth`).
- Englische Teilnahmeregeln („worldwide“, „residents of Germany“, „US residents only“) sind in `rules.json` (`de`, `atch_only`).


## Themen-Vorfilter (`topics.py`, `topics.json`)

Themen-Wolken nach Auswahl des Nutzers (2026-12-18): je Thema `status` raus / will / egal und ein Muster für Titel und Kurztext
(optional `and` = zweites Muster muss auch treffen, `skip` = Satzmuster, die nie zählen, `"on": false` schaltet ein Thema ab).
Entscheidung je Eintrag (`topics.assess`): mindestens ein Raus-Treffer und kein Will-Treffer → aussortiert mit Grund „Thema: <Name>“;
Raus und Will zugleich → bleibt, Vermerk `thema_konflikt`. Kalender/Mehrfach-Aktionen und Sammelseiten werden nie aussortiert.
Der Schritt läuft im Vorfilter nach den bisherigen Ausschlüssen, also vor Seitenabruf und Vorprüfung.

`mode` in `topics.json`: `dry` markiert nur (`topic_drop` auf Eintrag und Karte, Zähler in `status.json` › `prefilter` › `topics`),
`live` sortiert wirklich aus. Probelauf gegen den Bestand: `python topics_check.py` (Zusammenfassung), `python topics_check.py thema ID`,
`python topics_check.py konflikt`. Prüfsätze: `topics_corpus.json`; Tests: `python -m unittest test_topics`.
