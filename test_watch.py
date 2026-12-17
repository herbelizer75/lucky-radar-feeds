import unittest

import collector
import watch

PAGE = """<a href="/gewinnspiele/">Alle Gewinnspiele</a><a href="/gewinnspiele/adventskalender-2026/">Adventskalender 2026: täglich gewinnen</a>
<a href="/category/gewinnspiele/">Gewinnspiele</a><a href="https://fremd.de/gewinnspiel/x">Fremdes Gewinnspiel gewinnen</a>
<a href="/gewinnspiele/page/2/">Seite 2 Gewinnspiele</a><a href="/nachrichten/politik-heute">Politik</a>
<a href="/gewinnspiele/teilnahmebedingungen/">Teilnahmebedingungen Gewinnspiele</a><a href="/gewinnspiele/n/">Zur nächsten Seite wechseln</a><a href="/gewinnspiele/buch-verlosung-xyz/">Wir verlosen ein Buch an unsere Leser</a>"""


class Watch(unittest.TestCase):
    def test_entries_filter(self):
        got = watch.entries(PAGE, "https://magazin.de/gewinnspiele/", "https://magazin.de/gewinnspiele/", "magazin.de", collector.parse_list_page)
        self.assertEqual(sorted(e["link"] for e in got),
                         ["https://magazin.de/gewinnspiele/adventskalender-2026/", "https://magazin.de/gewinnspiele/buch-verlosung-xyz/"])

    def test_eligible_needs_three_ok_and_no_raus(self):
        orgs = {"gut.de": {"ok": 3, "raus": 0}, "wenig.de": {"ok": 2, "raus": 0}, "gemischt.de": {"ok": 5, "raus": 1}, "": {"ok": 9, "raus": 0}}
        self.assertEqual(watch.eligible(orgs), ["gut.de"])

    def test_pick_rotates_oldest_first(self):
        last = {"a.de": "2026-12-16", "b.de": "2026-12-10"}
        self.assertEqual(watch.pick(["a.de", "b.de", "c.de"], last, 2), ["c.de", "b.de"])

    def test_hub_from_known_cards_else_fallback(self):
        cards = [{"domain": "x.de", "org_url": "https://x.de/gewinnspiele/aktion-1"}, {"domain": "x.de", "org_url": "https://x.de/gewinnspiele/aktion-2"}]
        self.assertEqual(watch.hubs_for("x.de", cards)[0], "https://x.de/gewinnspiele/")
        self.assertEqual(watch.hubs_for("z.de", [{"domain": "z.de", "org_url": "https://z.de/2026/12/06/post"}]), ["https://z.de/gewinnspiele/", "https://z.de/gewinnspiel/"])
        self.assertEqual(watch.hubs_for("y.de", cards), ["https://y.de/gewinnspiele/", "https://y.de/gewinnspiel/"])


if __name__ == "__main__":
    unittest.main()


class BrandsTest(unittest.TestCase):
    def test_brand_hubs(self):
        out = watch.brand_hubs({"_hinweis": "x", "rewe.de": ["https://www.rewe.de/aktionen/gewinnspiele/"], "leer.de": []})
        self.assertEqual(list(out), ["rewe.de"])
