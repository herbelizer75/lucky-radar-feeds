import unittest

import to_comps


class Excluded(unittest.TestCase):
    def test_domain_and_subdomain(self):
        self.assertTrue(to_comps.is_excluded({"domain": "funke.fun"}, {"funke.fun"}))
        self.assertTrue(to_comps.is_excluded({"domain": "gewinn.funke.fun"}, {"funke.fun"}))
        self.assertFalse(to_comps.is_excluded({"domain": "notfunke.fun"}, {"funke.fun"}))

    def test_name_without_dot_matches_group(self):
        self.assertTrue(to_comps.is_excluded({"domain": "lecker.de", "org": "FUNKE Digital GmbH"}, {"funke"}))
        self.assertTrue(to_comps.is_excluded({"domain": "funke.fun", "org": None}, {"funke"}))
        self.assertFalse(to_comps.is_excluded({"domain": "lidl.de", "org": "Lidl"}, {"funke"}))

    def test_empty_entries_ignored(self):
        self.assertFalse(to_comps.is_excluded({"domain": "lidl.de"}, {"", None}))


if __name__ == "__main__":
    unittest.main()


class Observed(unittest.TestCase):
    known = [{"id": "a", "domain": "eurogamer.de"}, {"id": "b", "domain": "shop.de"}, {"id": "c", "domain": "shop.de"},
             {"id": "d", "domain": "x.de"}]

    def test_login_counts_from_one(self):
        r = to_comps.observed_blocks(self.known, [{"id": "a", "obs": {"login": True}}])
        self.assertEqual(r, {"eurogamer.de": "Konto nötig (von dir beobachtet)"})

    def test_social_and_receipt_need_two_actions(self):
        self.assertEqual(to_comps.observed_blocks(self.known, [{"id": "b", "obs": {"social": True}}]), {})
        r = to_comps.observed_blocks(self.known, [{"id": "b", "obs": {"social": True}}, {"id": "c", "obs": {"social": True}}])
        self.assertEqual(r, {"shop.de": "nur Social Media (von dir beobachtet)"})

    def test_unknown_ids_and_false_flags_ignored(self):
        r = to_comps.observed_blocks(self.known, [{"id": "zzz", "obs": {"login": True}}, {"id": "d", "obs": {"login": False}}])
        self.assertEqual(r, {})




class SchemaVertrag(unittest.TestCase):
    """Sammler -> Cloud: Die Felder, die to_comps.py liest, liefert enrich.card() tatsächlich."""

    def test_card_builds_doc(self):
        import enrich
        from datetime import date
        from test_enrich import ITEM, details
        card = enrich.card(ITEM, details(terms="Die Teilnahme ist kostenlos. Teilnahme ab 18 Jahren. Wohnsitz in Deutschland."), date(2026, 12, 13))
        doc = to_comps.build_doc(card, "2026-12-13", [{"name": "Haus & Garten"}], ["Mainz"], None)
        for key in ("title", "domain", "pre", "belege"):
            self.assertIn(key, doc)

    def test_schema_constants_match(self):
        import enrich
        self.assertEqual(enrich.SCHEMA, to_comps.SUPPORTED_SCHEMA)

    def test_newer_schema_aborts(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cards.json"
            p.write_text(json.dumps({"schema": 99, "cards": []}), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                to_comps.read_cards(p)
            self.assertEqual(cm.exception.code, 2)
            p.write_text(json.dumps({"cards": []}), encoding="utf-8")  # alt ohne Feld = Version 1
            self.assertEqual(to_comps.read_cards(p), ([], 1))


class FormularFelder(unittest.TestCase):
    def doc(self, **extra):
        import enrich
        from datetime import date
        from test_enrich import ITEM, details
        d = details(terms="Teilnahme kostenlos.", org_url="https://marke.de/aktion?utm_source=x&id=7&fbclid=abc")
        d.update(extra)
        card = enrich.card(ITEM, d, date(2026, 12, 13))
        return to_comps.build_doc(card, "2026-12-13", [{"name": "Haus & Garten"}], [], None)

    def test_tracking_removed_from_url(self):
        self.assertEqual(self.doc()["url"], "https://marke.de/aktion?id=7")

    def test_form_summary_and_question(self):
        import formscan
        page = '<form><input type="email" name="mail" required><label for="a">Wie heißt die Hauptstadt von Frankreich?</label><input id="a" name="antwort" required></form>'
        doc = self.doc(formular=formscan.scan(page, "https://marke.de/aktion"))
        self.assertEqual(doc["q"], "Wie heißt die Hauptstadt von Frankreich?")
        self.assertEqual(doc["form"]["pflicht"], 2)
        self.assertIsNone(self.doc()["form"])

    def test_clean_url_same_as_formscan(self):
        import formscan
        u = "https://x.de/a?utm_campaign=1&b=2&gclid=z"
        self.assertEqual(to_comps.clean_url(u), formscan.clean_url(u))


class TopicTest(unittest.TestCase):
    def test_topic_hit(self):
        c = {"title": "2 Fanpakete „Angry Birds 3“", "prize": "", "org": "X", "domain": "x.de"}
        self.assertEqual(to_comps.topic_hit(c, ["angry birds"]), "angry birds")
        self.assertIsNone(to_comps.topic_hit(c, ["lego", "ab"]))

    def test_mehrere_gewinne_bleiben(self):
        c = {"title": "Adventsverlosung", "prize": "Lego-Set, Gutschein und Reisekoffer", "org": "X", "domain": "x.de"}
        self.assertIsNone(to_comps.topic_hit(c, ["lego"]))
        c["prize"] = "Lego-Set und 2 Lego-Figuren"
        self.assertEqual(to_comps.topic_hit(c, ["lego"]), "lego")
        c["prize"] = "Lego-Set u. a."
        self.assertIsNone(to_comps.topic_hit(c, ["lego"]))

    def test_veranstalter_immer(self):
        c = {"title": "Gewinnspiel", "prize": "Reise", "org": "LEGO GmbH", "domain": "lego.com"}
        self.assertEqual(to_comps.topic_hit(c, ["lego"]), "lego")


class LokalTest(unittest.TestCase):
    def test_obs_lokal_sperrt_veranstalter(self):
        known = [{"id": "a--1", "domain": "kn-online.de"}]
        out = to_comps.observed_blocks(known, [{"id": "a--1", "obs": {"lokal": True}}])
        self.assertIn("kn-online.de", out)
        self.assertIn("lokal", out["kn-online.de"].lower())


class KontoLohntTest(unittest.TestCase):
    def test_account_worth(self):
        c = {"why": ["Konto nötig"], "value": 5000}
        self.assertTrue(to_comps.account_worth(c, 1000))
        self.assertFalse(to_comps.account_worth({"why": ["Konto nötig"], "value": 500}, 1000))
        self.assertFalse(to_comps.account_worth({"why": ["Konto nötig", "Social Media"], "value": 5000}, 1000))
        self.assertFalse(to_comps.account_worth(c, 0))


class CloudAusgabe(unittest.TestCase):
    """Aufruf wie in der Cloud-Routine: python3 -I to_comps.py prepare/finish, mit relativem --out."""

    def run_skript(self, d, *args):
        import subprocess
        import sys
        from pathlib import Path
        skript = str(Path(to_comps.__file__).resolve())
        r = subprocess.run([sys.executable, "-I", skript, *args], cwd=d, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def lauf(self, d, finish_extra=(), versions=None, known=()):
        import json
        from pathlib import Path
        d = Path(d)
        cards = [{"link": f"https://v.de/{i}", "verdict": "ok", "title": f"Gewinn Nummer {i:03d}", "domain": "marke.de",
                  "org_url": f"https://marke.de/aktion-{i:03d}", "deadline": "2027-01-31"} for i in range(55)]
        for name, data in (("cards.json", {"schema": 1, "cards": cards}), ("settings.json", {"data": {"categories": [], "regions": []}}),
                           ("known.json", list(known)), ("versions.json", versions or {})):
            (d / name).write_text(json.dumps(data), encoding="utf-8")
        self.run_skript(d, "prepare", "--cards", "cards.json", "--settings", "settings.json", "--known", "known.json",
                        "--today", "2026-12-24", "--out", "out")
        self.run_skript(d, "finish", "--out", "out", "--url", "https://claude.ai/artifact/x", *finish_extra)
        read = lambda n: json.loads((d / "out" / n).read_text(encoding="utf-8"))  # noqa: E731
        return d, read

    def test_files_im_format_von_db_write_files(self):
        import os
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            d, read = self.lauf(tmp)
            a, b = read("writes_1.json"), read("writes_2.json")
            self.assertEqual((len(a["files"]), len(b["files"])), (50, 5))
            self.assertEqual((a["action"], a["url"]), ("batch", "https://claude.ai/artifact/x"))
            for body in (a, b):
                for w, f in zip(body["writes"], body["files"]):
                    self.assertEqual(set(w), {"collection", "doc_id", "file_path", "op"})  # alt unverändert
                    self.assertEqual(f, {"op": "set", "path": "comps/" + w["doc_id"], "file_path": w["file_path"]})
                    self.assertTrue(os.path.isabs(f["file_path"]))
                    self.assertTrue(Path(f["file_path"]).is_file())
                    self.assertEqual(Path(f["file_path"]).parent.resolve(), (d / "out" / "docs").resolve())

    KNOWN = [{"id": "alt--1", "deadline": "2026-12-23", "active": "ja"}, {"id": "alt--2", "deadline": "2026-12-01", "active": "unbekannt"},
             {"id": "schon-nein", "deadline": "2026-12-01", "active": "nein"}, {"id": "heute", "deadline": "2026-12-24", "active": "ja"},
             {"id": "ohne-frist", "deadline": None, "active": "ja"}, {"id": "ohne-version", "deadline": "2026-12-01", "active": "ja"}]

    def test_pflege_nur_abgelaufene_mit_version(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            versions = {"alt--1": 3, "alt--2": 1, "schon-nein": 2, "heute": 1, "ohne-frist": 1}
            d, read = self.lauf(tmp, ("--versions", "versions.json"), versions, self.KNOWN)
            self.assertEqual(read("pflege_1.json"), {"ops": [
                {"op": "merge", "path": "comps/alt--1", "data": {"active": "nein"}, "ifVersion": 3},
                {"op": "merge", "path": "comps/alt--2", "data": {"active": "nein"}, "ifVersion": 1}]})
            summary = read("summary.json")
            self.assertEqual(len(summary["pflege_files"]), 1)
            self.assertEqual(summary["count"]["pflege"], {"inaktiv": 2, "ohne_version": 1})

    def test_pflege_je_50(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            known = [{"id": f"k{i}", "deadline": "2026-12-01", "active": "ja"} for i in range(51)]
            d, read = self.lauf(tmp, ("--versions", "versions.json"), {k["id"]: 1 for k in known}, known)
            self.assertEqual((len(read("pflege_1.json")["ops"]), len(read("pflege_2.json")["ops"])), (50, 1))

    def test_ohne_versions_keine_pflege(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d, read = self.lauf(tmp, known=self.KNOWN)
            self.assertFalse((d / "out" / "pflege_1.json").exists())
            self.assertNotIn("pflege_files", read("summary.json"))


class GeseheneLinks(unittest.TestCase):
    """feedstate.seen: Kürzel statt Adressen, verschwundene Links fallen raus, das Skript führt die Liste selbst."""

    def lauf(self, d, seen, cards):
        import json
        import subprocess
        import sys
        from pathlib import Path
        d = Path(d)
        for name, data in (("cards.json", {"schema": 1, "cards": cards}), ("settings.json", {"categories": [], "regions": []}), ("seen.json", seen)):
            (d / name).write_text(json.dumps(data), encoding="utf-8")
        skript = str(Path(to_comps.__file__).resolve())
        for args in (["prepare", "--cards", "cards.json", "--settings", "settings.json", "--seen", "seen.json", "--today", "2026-12-24", "--out", "out"],
                     ["finish", "--out", "out"]):
            r = subprocess.run([sys.executable, "-I", skript, *args], cwd=d, capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((d / "out" / "summary.json").read_text(encoding="utf-8"))

    def card(self, n, **extra):
        return {"link": f"https://v.de/{n}", "verdict": "ok", "title": f"Gewinn {n}", "domain": "marke.de", "org_url": f"https://marke.de/{n}", **extra}

    def test_alte_adressen_werden_kuerzel_tote_fallen_raus(self):
        import tempfile
        k = to_comps.kurz
        cards = [self.card("a"), self.card("b", also=["https://v.de/b2"]), self.card("c"), self.card("neu")]
        with tempfile.TemporaryDirectory() as d:
            s = self.lauf(d, ["https://v.de/a", "https://v.de/weg", "https://v.de/b2", k("https://v.de/c")], cards)
        self.assertEqual(s["count"]["eingetragen_ok"], 2)  # b (nur Zweitlink gesehen) und neu; a und c sind bekannt
        self.assertEqual(s["seen"], [k(x) for x in ("https://v.de/a", "https://v.de/b2", "https://v.de/c", "https://v.de/b", "https://v.de/neu")])
        self.assertEqual(len(k("https://v.de/a")), 12)

    def test_zweiter_lauf_findet_nichts_neues(self):
        import tempfile
        cards = [self.card("a"), self.card("r", verdict="raus", why=["Kauf nötig"])]
        with tempfile.TemporaryDirectory() as d:
            erst = self.lauf(d, [], cards)
            zweit = self.lauf(d, erst["seen"], cards)
        self.assertEqual((zweit["count"]["eingetragen_ok"], zweit["count"]["raus"], zweit["new_seen"]), (0, {}, []))
        self.assertEqual(zweit["seen"], erst["seen"])

    def test_leere_sammlerdaten_loeschen_nichts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = self.lauf(d, ["https://v.de/a"], [])
        self.assertEqual(s["seen"], [to_comps.kurz("https://v.de/a")])

    def test_obergrenze_behaelt_die_neuesten(self):
        self.assertEqual(to_comps.merge_seen(["a", "b"], ["c"], limit=2), ["b", "c"])


class Wertgrenze(unittest.TestCase):
    """Kleinpreise (Schätzung des Hilfsagenten bzw. Wert aus dem Sammler) kommen nicht ins Dashboard."""

    def lauf(self, d, werte, settings=None, karten=None):
        import json
        import subprocess
        import sys
        from pathlib import Path
        d = Path(d)
        cards = karten or [{"link": f"https://v.de/{i}", "verdict": "ok", "title": f"Gewinn {i}", "domain": "marke.de",
                            "org_url": f"https://marke.de/{i}"} for i in range(1, len(werte) + 1)]
        cls = {str(i): {"ortsgebunden": False, "ort": None, "wert": w} for i, w in enumerate(werte, 1)}
        for name, data in (("cards.json", {"schema": 1, "cards": cards}), ("settings.json", {"categories": [], "regions": [], **(settings or {})}), ("cls.json", cls)):
            (d / name).write_text(json.dumps(data), encoding="utf-8")
        skript = str(Path(to_comps.__file__).resolve())
        for args in (["prepare", "--cards", "cards.json", "--settings", "settings.json", "--today", "2026-12-24", "--out", "out"],
                     ["finish", "--out", "out", "--classified", "cls.json"]):
            r = subprocess.run([sys.executable, "-I", skript, *args], cwd=d, capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
        s = json.loads((d / "out" / "summary.json").read_text(encoding="utf-8"))
        docs = {p: json.loads((d / "out" / "docs" / f"{p}.json").read_text(encoding="utf-8")) for p in s["ids"]}
        return s, docs, (d / "out" / "classify.txt").read_text(encoding="utf-8")

    def test_unter_100_raus_unbekannt_bleibt(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s, docs, _ = self.lauf(d, [15, 99, 100, 800, None, "viel"])
        self.assertEqual(sorted(x["title"] for x in docs.values()), ["Gewinn 3", "Gewinn 4", "Gewinn 5", "Gewinn 6"])
        self.assertEqual(s["count"]["raus"], {"Wert unter 100 €": 2})
        self.assertIn(to_comps.kurz("https://v.de/1"), s["seen"])
        nach = {x["title"]: (x["value"], x["valueBasis"]) for x in docs.values()}
        self.assertEqual(nach["Gewinn 4"], (800, "geschätzt"))
        self.assertEqual(nach["Gewinn 5"], (None, "unbekannt"))

    def test_hoeherer_wert_zaehlt(self):
        import tempfile
        karten = [{"link": "https://v.de/1", "verdict": "ok", "title": "Gewinn 1", "domain": "m.de", "value": 5000},
                  {"link": "https://v.de/2", "verdict": "ok", "title": "Gewinn 2", "domain": "m.de", "value": 20}]
        with tempfile.TemporaryDirectory() as d:
            s, docs, _ = self.lauf(d, [30, None], karten=karten)
        self.assertEqual([x["value"] for x in docs.values()], [5000])

    def test_einstellung_minValue_und_aus(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(self.lauf(d, [15, 200], {"minValue": 0})[1]), 2)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(self.lauf(d, [15, 200], {"minValue": 250})[1]), 0)

    def test_gewinn_steht_in_der_pruefliste(self):
        import tempfile
        karten = [{"link": "https://v.de/1", "verdict": "ok", "title": "Großes Herbsträtsel", "domain": "m.de", "prize": "3x ein Kochbuch"}]
        with tempfile.TemporaryDirectory() as d:
            _, _, zeilen = self.lauf(d, [None], karten=karten)
        self.assertIn("[Gewinn: 3x ein Kochbuch]", zeilen)
