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
