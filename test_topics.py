import json
import re
import unittest
from datetime import date
from pathlib import Path

import prefilter as pf
import topics

HERE = Path(__file__).parent
CFG = topics.load()
BY_ID = {t["id"]: t for t in CFG["topics"]}


def drops(text):
    return topics.assess(text, CFG)["drop"]


class Konfiguration(unittest.TestCase):
    def test_gueltig(self):
        raw = json.loads((HERE / "topics.json").read_text(encoding="utf-8"))
        ids = [t["id"] for t in raw["topics"]]
        self.assertEqual(len(ids), len(set(ids)), "doppelte Themen-ID")
        self.assertIn(raw["mode"], ("dry", "live"))
        for t in raw["topics"]:
            self.assertIn(t["status"], ("raus", "will", "egal"), t["id"])
            for key in ("pattern", "and", "skip"):
                if t.get(key):
                    re.compile(t[key])

    def test_nutzerauswahl_vom_2026_12_18(self):
        raus = [t for t in CFG["topics"] if t["status"] == "raus"]
        will = [t for t in CFG["topics"] if t["status"] == "will"]
        self.assertEqual((len(raus), len(will)), (42, 23))


class Korpus(unittest.TestCase):
    def test_korpus(self):
        corpus = json.loads((HERE / "topics_corpus.json").read_text(encoding="utf-8"))
        for tid, cases in corpus.items():
            if tid.startswith("_"):
                continue
            self.assertIn(tid, BY_ID, tid)
            names = lambda text: [n for _i, n, _s in topics.hits(text, CFG) if n == BY_ID[tid]["name"]]
            for text in cases.get("match", []):
                self.assertTrue(names(text), f"{tid} sollte treffen: {text}")
            for text in cases.get("nomatch", []):
                self.assertFalse(names(text), f"{tid} darf nicht treffen: {text}")


class Entscheidung(unittest.TestCase):
    def test_raus_ohne_will_wird_aussortiert(self):
        self.assertEqual(drops("Motorrad-Zubehör, jedes Los gewinnt"), "Motorrad")
        self.assertEqual(drops("DVD-Box „Ringe der Macht“ Staffel 2"), "DVD, Blu-ray & Serien")

    def test_raus_und_will_ist_konflikt_und_bleibt(self):
        a = topics.assess("34 AIDA-Gutscheine im Kalender-Gewinn", CFG)
        self.assertTrue(a["raus"] and a["will"])
        a = topics.assess("Recruiting NOW iPhone 18 Pro", CFG)
        self.assertTrue(a["konflikt"])
        self.assertIsNone(a["drop"])

    def test_kalender_und_sammelseiten_werden_nie_aussortiert(self):
        self.assertEqual(topics.form_of("MOTORRAD Adventskalender"), "kalender")
        self.assertIsNone(drops("MOTORRAD Adventskalender"))
        self.assertEqual(topics.form_of("Alle Adventskalender-Gewinnspiele 2026 in der Übersicht"), "sammel")

    def test_egal_und_ohne_treffer_bleiben(self):
        self.assertIsNone(drops("Thermomix TM7 (8x)"))
        self.assertIsNone(drops("Konstruktionsbohrer-Set gewinnen"))  # Heimwerken = egal
        self.assertIsNone(drops("Mitmachen und"))

    def test_fuellwort_gewinnspiel_ist_kein_spiel(self):
        self.assertIsNone(drops("Gewinnspiel: Staubsauger von Dyson"))
        self.assertIsNone(drops("Verlosung einer Powerbank"))

    def test_wortgrenzen(self):
        for text in ("Hunderte Preise zu gewinnen", "iPhone Duo gewinnen (bei Online-Buchung)", "Romantik-Wochenende im Spa-Hotel",
                     "Audio-Technica Bluetooth-Kopfhörer", "Reise nach Bayern für 2"):
            self.assertIsNone(drops(text), text)

    def test_radio_nur_mit_anruf(self):
        self.assertIsNone(drops("Radio Erft: 150-€-Gutschein online"))
        self.assertEqual(drops("antenne 1: Hotline anrufen und 1.000 € gewinnen"), "Radio-Gewinnspiele mit Anruf/Hotline")

    def test_thema_abschalten(self):
        cfg = {"mode": "dry", "topics": [dict(t) for t in CFG["topics"] if t["id"] != "motorrad"]}
        self.assertIsNone(topics.assess("Motorrad-Zubehör, jedes Los gewinnt", cfg)["drop"])


def item(title, summary="", link=None):
    return {"title": title, "summary": summary, "source": "test", "first_seen": "2026-12-08T10:00:00Z", "link": link or title}


class Vorfilter(unittest.TestCase):
    def run_pf(self, mode, *items):
        cfg = dict(CFG, mode=mode)
        items = list(items)
        stats = pf.apply(items, date(2026, 12, 8), cfg)
        return items, stats

    def test_probelauf_markiert_nur(self):
        (a, b), stats = self.run_pf("dry", item("Motorrad-Zubehör gewinnen"), item("Thermomix TM7 gewinnen"))
        self.assertIsNone(a["excluded"])
        self.assertEqual(a["topic_drop"], "Motorrad")
        self.assertNotIn("topic_drop", b)
        self.assertEqual(stats["topics"]["drop"], {"Motorrad": 1})
        self.assertEqual(stats["kept"], 2)

    def test_scharf_sortiert_mit_grund_aus(self):
        (a, b), stats = self.run_pf("live", item("Motorrad-Zubehör gewinnen"), item("Thermomix TM7 gewinnen"))
        self.assertEqual(a["excluded"], "Thema: Motorrad")
        self.assertIsNone(b["excluded"])
        self.assertEqual(stats["excluded"], {"Thema: Motorrad": 1})

    def test_konflikt_wird_vermerkt_und_bleibt(self):
        (a,), stats = self.run_pf("live", item("Recruiting NOW iPhone 18 Pro"))
        self.assertIsNone(a["excluded"])
        self.assertIn("thema_konflikt", a["flags"])
        self.assertEqual(stats["topics"]["konflikt"], 1)

    def test_kalender_bleibt_auch_scharf(self):
        (a,), stats = self.run_pf("live", item("MOTORRAD Adventskalender 2026"))
        self.assertIsNone(a["excluded"])
        self.assertEqual(stats["topics"]["kalender"], 1)

    def test_vorhandene_ausschluesse_haben_vorrang(self):
        (a,), _ = self.run_pf("live", item("Motorrad gewinnen", "Kassenbon hochladen"))
        self.assertEqual(a["excluded"], "Kauf/Kassenbon nötig")


if __name__ == "__main__":
    unittest.main()
