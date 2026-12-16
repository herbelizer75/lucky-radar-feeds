import unittest

import collector

CHECKER = """
<a href="/gewinnspiel/vw-buzz-12/">Hoher Preis, noch offen: HARIBO Goldbären Gewinnspiel Hoher Preis: Volkswagen ID.Buzz →</a>
<a href="/gewinnspiel/vw-buzz-12/">★ Volkswagen ID.Buzz bis 31.01. · HARIBO Deutschland</a>
<a href="/gewinnspiel/kalender-9/">★ HAZ/NP Adventskalender: Renault 5 bis 24.12. · HAZ und Neue Presse</a>
<a href="/veranstalter/haribo/">HARIBO Deutschland</a>
"""

KOSTENLOS = """
<a href="/printmedien">Gratis Zeitschriften</a>
<a href="/edeka-gewinnspiel">EDEKA Gewinnspiel Birne Rouge: Wellness-Auszeit am Bodensee</a>
<a href="/edeka-gewinnspiel">weiterlesen&gt;&gt;</a>
<a href="/edeka-gewinnspiel">Zum Angebot</a>
"""


class ListPages(unittest.TestCase):
    def test_checker_star_anchor(self):
        e = collector.parse_list_page(CHECKER, "https://gewinnspielchecker.de/neueste/", r"/gewinnspiel/[^/]+/?$")
        self.assertEqual([x["link"] for x in e], ["https://gewinnspielchecker.de/gewinnspiel/vw-buzz-12/",
                                                   "https://gewinnspielchecker.de/gewinnspiel/kalender-9/"])
        self.assertEqual(e[0]["title"], "Volkswagen ID.Buzz")
        self.assertEqual(e[0]["summary"], "Von HARIBO Deutschland. Teilnahme bis 31.01.")

    def test_require_text_drops_navigation(self):
        e = collector.parse_list_page(KOSTENLOS, "https://www.kostenlos.de/gewinnspiele", r"^https://www\.kostenlos\.de/[a-z0-9-]+$", "weiterlesen")
        self.assertEqual([x["link"] for x in e], ["https://www.kostenlos.de/edeka-gewinnspiel"])
        self.assertTrue(e[0]["title"].startswith("EDEKA Gewinnspiel"))

    def test_deadline_is_found_in_prefilter(self):
        import prefilter
        from datetime import date
        e = collector.parse_list_page(CHECKER, "https://gewinnspielchecker.de/", r"/gewinnspiel/[^/]+/?$")[0]
        dl = prefilter.find_deadline(f"{e['title']} {e['summary']}", date(2026, 12, 16))
        self.assertEqual(dl.isoformat(), "2027-01-31")


if __name__ == "__main__":
    unittest.main()
