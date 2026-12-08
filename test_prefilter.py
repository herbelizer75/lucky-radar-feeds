import unittest
from datetime import date

import prefilter as pf


def item(title, summary="", source="test", seen="2026-12-08T10:00:00Z", link=None):
    return {"title": title, "summary": summary, "source": source, "first_seen": seen, "link": link or title}


class Vorfilter(unittest.TestCase):
    def run_one(self, *items, today=date(2026, 12, 8)):
        items = list(items)
        pf.apply(items, today)
        return items

    def test_frist_ohne_jahr_springt_ins_naechste_jahr(self):
        self.assertEqual(pf.find_deadline("Teilnahme bis 05.05.. Kauf nicht erwähnt.", date(2026, 12, 8)), date(2027, 5, 5))
        self.assertEqual(pf.find_deadline("Teilnahme bis 31.12..", date(2026, 12, 8)), date(2026, 12, 31))
        self.assertEqual(pf.find_deadline("Teilnahmeschluss 19.12.2026 – 1 ×", date(2026, 12, 8)), date(2026, 12, 19))
        self.assertEqual(pf.find_deadline("vom 1. bis 24. Dezember 2026", date(2026, 12, 8)), date(2026, 12, 24))

    def test_aussortieren(self):
        a, b, c, d = self.run_one(
            item("Volksbank Adventskalender 2026 (nur Kunden und Mitglieder)"),
            item("X Gewinnspiel", "Teilnahme bis 06.12.2026"),
            item("Y Gewinnspiel", "Kassenbon hochladen und gewinnen"),
            item("Stadtwerke Gewinnspiel", "Mitmachen kann jeder, auch wer kein Kunde ist. Kein Kauf nötig."),
        )
        self.assertEqual(a["excluded"], "nur Kunden/Mitglieder")
        self.assertEqual(b["excluded"], "abgelaufen")
        self.assertEqual(c["excluded"], "Kauf/Kassenbon nötig")
        self.assertIsNone(d["excluded"])

    def test_konto_und_social(self):
        a, b, c, d, e, f = self.run_one(
            item("dm Adventskalender 2026", "Kostenlos mit dm-Konto bis 24.12. mitmachen."),
            item("ROSSMANN App-Adventskalender", "ROSSMANN-App herunterladen, vollständig registrieren"),
            item("Lufthansa City Center: Advents-Gewinnspiel auf Instagram"),
            item("Bosch Hundefutter", "Auf der Facebook-Seite „Mein Chihuahua“ findet ein Gewinnspiel statt"),
            item("GTA Keys Gewinnspiel", "Man muss sich nicht registrieren."),
            item("COOPOP Gewinnspiel: E-Bike", "Nimm per Newsletter-Anmeldung teil."),
        )
        self.assertEqual(a["excluded"], "Konto/Registrierung nötig")
        self.assertEqual(b["excluded"], "Konto/Registrierung nötig")
        self.assertEqual(c["excluded"], "Social-Media-Teilnahme")
        self.assertEqual(d["excluded"], "Social-Media-Teilnahme")
        self.assertIsNone(e["excluded"])
        self.assertIsNone(f["excluded"])

    def test_dubletten(self):
        a, b, c, d = self.run_one(
            item("Fressnapf Adventskalender Gewinnspiel 2026: 58 Sachpreise", link="a"),
            item("Fressnapf Adventskalender 2026: Tolle Preise gewinnen", link="b", seen="2026-12-08T11:00:00Z"),
            item("Einfach-Sparsam.de Gewinnspiel: 400 Euro Bargeld im Dezember", link="c"),
            item("Einfach-Sparsam.de Gewinnspiel: 750 Euro Bargeld im Dezember", link="d"),
        )
        self.assertEqual(b["dup_of"], "a")
        self.assertIsNone(d["dup_of"])
        self.assertIsNone(c["dup_of"])


if __name__ == "__main__":
    unittest.main()
