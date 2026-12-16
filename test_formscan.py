import unittest

import formscan

SIMPLE = """<html><body><form action="/teilnehmen" method="post" id="gw"><label for="m">E-Mail-Adresse *</label><input type="email" id="m" name="email" required>
<input type="hidden" name="x" value="1"><label><input type="checkbox" name="agb" required> Ich akzeptiere die Teilnahmebedingungen</label>
<label><input type="checkbox" name="nl"> Ich möchte den Newsletter erhalten</label><button type="submit">Mitmachen</button></form></body></html>"""
QUIZ = """<form><input name="vorname" placeholder="Vorname" required><input name="nachname" placeholder="Nachname" required>
<input name="plz" placeholder="PLZ" required><label for="a">Wie viele Türchen hat ein Adventskalender?</label><input id="a" name="antwort" required>
<input type="email" name="mail" required></form>"""
UPLOAD = """<form><input type="email" name="e" required><input type="file" name="bon" required><input name="vorname" required></form>"""
SEARCH = """<form role="search" action="/s"><input type="search" name="s"></form>"""
EMBED = """<div><iframe src="https://form.typeform.com/to/abc123?utm_source=x"></iframe></div>"""


class Scan(unittest.TestCase):
    def test_simple(self):
        r = formscan.scan(SIMPLE, "https://x.de/aktion")
        self.assertEqual(r["felder"], ["email"])
        self.assertEqual(r["pflicht"], 2)  # E-Mail + AGB-Haken
        self.assertEqual(r["aufwand"], "gering")
        self.assertEqual([c["werbung"] for c in r["checkboxen"]], [False, True])
        self.assertEqual(r["action"], "https://x.de/teilnehmen")

    def test_question(self):
        r = formscan.scan(QUIZ, "https://x.de/")
        self.assertEqual(r["frage"], "Wie viele Türchen hat ein Adventskalender?")
        self.assertEqual(r["aufwand"], "mittel")
        self.assertIn("plz", r["felder"])

    def test_upload_is_high_effort(self):
        r = formscan.scan(UPLOAD, "https://x.de/")
        self.assertTrue(r["upload"])
        self.assertEqual(r["aufwand"], "hoch")

    def test_search_form_ignored_and_none(self):
        self.assertIsNone(formscan.scan(SEARCH, "https://x.de/"))
        self.assertIsNone(formscan.scan("", "https://x.de/"))
        self.assertIsNone(formscan.scan("<p>nichts</p>", "https://x.de/"))

    def test_embed(self):
        r = formscan.scan(EMBED, "https://x.de/")
        self.assertEqual(r["embed"], "form.typeform.com")
        self.assertTrue(r["embed_url"].startswith("https://form.typeform.com/to/abc123"))

    def test_clean_url(self):
        self.assertEqual(formscan.clean_url("https://x.de/a?utm_source=m&id=5&fbclid=zz#f"), "https://x.de/a?id=5#f")
        self.assertEqual(formscan.clean_url("https://x.de/a"), "https://x.de/a")


if __name__ == "__main__":
    unittest.main()


class Kommentar(unittest.TestCase):
    def test_comment_form_ignored(self):
        html = '<form action="/wp-comments-post.php" id="commentform"><textarea name="comment"></textarea><input name="author"><input type="email" name="email"></form>'
        self.assertIsNone(formscan.scan(html, "https://x.de/"))
