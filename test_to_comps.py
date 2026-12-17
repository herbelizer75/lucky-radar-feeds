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
