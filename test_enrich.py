"""Tests der Vorprüfung ohne Netz: Regeln, Urteil, Fundstellen-Parser."""
import time
import unittest
from datetime import date

import enrich

TODAY = date(2026, 12, 13)
ITEM = {"link": "https://example.org/a", "source": "test", "title": "Kaffeevollautomat im Wert von 899 € gewinnen",
        "summary": "", "first_seen": "2026-12-12T10:00:00Z"}


def details(terms="", action="", agg="", struct=None, org_url="https://marke.de/gewinnspiel"):
    texts = [(lbl, t) for lbl, t in (("Bedingungen", terms), ("Aktionsseite", action), ("Fundstelle", agg)) if t]
    ev = {}
    for name in enrich.RULES:
        hit = enrich.find_rule(name, texts)
        if hit:
            ev[name] = {"satz": hit[0], "aus": hit[1]}
    return {"struct": struct or {}, "ev": ev, "org_url": org_url, "terms_url": "https://marke.de/tnb" if terms else None,
            "deadline": "2026-12-31", "form": True}


class Rules(unittest.TestCase):
    def verdict(self, **kw):
        return enrich.verdict(ITEM, details(**kw), TODAY)

    def test_ok_with_terms(self):
        v, why, warn = self.verdict(terms="Teilnahmeberechtigt sind Personen mit Wohnsitz in Deutschland. Die Teilnahme ist kostenlos und unabhängig von einem Kauf.")
        self.assertEqual(v, "ok", (why, warn))

    def test_account_required(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Für die Teilnahme ist eine Registrierung erforderlich.")
        self.assertEqual((v, why), ("raus", ["Konto nötig"]))

    def test_conditional_facebook_clause_is_not_exclusion(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos. Im Falle eines Facebook-Gewinnspiels ist für die Teilnahme zudem ein gültiger Facebook-Account erforderlich. Besonderheiten für Facebook-Gewinnspiele: Die Teilnahme an einem Facebook-Gewinnspiel erfolgt durch Kommentar unter dem Beitrag.")
        self.assertEqual(v, "ok", why)

    def test_share_buttons_are_not_social_entry(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos.", action="Artikel auf Facebook teilen. Beitrag teilen.")
        self.assertEqual(v, "ok", why)

    def test_instagram_comment_entry(self):
        v, why, _ = self.verdict(terms="Die Teilnahme am Gewinnspiel erfolgt durch einen Kommentar unter dem Gewinnspiel-Post auf Instagram.")
        self.assertIn("Social Media", why)

    def test_negated_registration(self):
        for t in ("Zur Teilnahme an der Aktion ist keine vorherige Registrierung erforderlich.", "Keine Anmeldung erforderlich!",
                  "Voraussetzung ist die Anmeldung zum Newsletter.", "Für jedes Türchen ist eine neue Anmeldung erforderlich."):
            v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos. " + t)
            self.assertNotIn("Konto nötig", why, t)

    def test_words_containing_folg_are_not_social(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Kostenlos. Der Versand erfolgt per Post durch einen beauftragten Dritten (Post, Spedition, Profil).")
        self.assertNotIn("Social Media", why)

    def test_instagram_in_title(self):
        item = dict(ITEM, title="4 Trikots (OSMAB, Instagram)")
        self.assertIn("Social Media", enrich.verdict(item, details(terms="Wohnsitz in Deutschland."), TODAY)[1])

    def test_social_with_form_alternative(self):
        for t in ("Die Teilnahme erfolgt über Instagram oder das Gewinnspiel-Formular im Magazin.",
                  "Die Teilnahme erfolgt ausschließlich über das Formular, nicht über die Kommentarfunktion unter dem Beitrag.",
                  "Es werden nur Einsendungen an die angegebene E-Mail Adresse sowie Kommentare auf unserer Facebook-Seite berücksichtigt.",
                  "Folgen Sie uns auf Facebook und Instagram und bleiben Sie auf dem Laufenden.",
                  "Bei einer Teilnahme an einem Gewinnspiel durch Nutzung der Kommentar-Funktion in Facebook wird der Name angezeigt."):
            v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos. " + t)
            self.assertNotIn("Social Media", why, t)

    def test_receipt(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Zur Teilnahme den Kassenbon hochladen.")
        self.assertIn("Kauf nötig", why)

    def test_directory_text_only_warns(self):
        v, why, warn = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos.", agg="Teilnahme nur mit Kundenkonto erforderlich.")
        self.assertEqual((v, why), ("unklar", ["Hinweise prüfen"]))  # Verdacht nur aus der Fundstelle: selbst prüfen
        self.assertIn("Fundstelle nennt evtl. Konto", warn)

    def test_excluded_from_participation_is_not_ended(self):
        v, why, _ = self.verdict(terms="Wohnsitz in Deutschland. Die Teilnahme ist kostenlos.", action="Mitarbeiter sind von der Teilnahme am Gewinnspiel ausgeschlossen.")
        self.assertEqual(v, "ok", why)

    def test_unclear_without_evidence(self):
        v, why, _ = self.verdict(action="Jetzt mitmachen und gewinnen!")
        self.assertEqual(v, "unklar")
        self.assertIn("Kostenfreiheit nicht belegt", why)

    def test_structured_checker_fields(self):
        v, why, _ = self.verdict(struct={"de": "ja", "kauf": "Ohne Kauf bestätigt", "konto": "nein", "news": "nein", "weg": "Formular"})
        self.assertEqual(v, "ok", why)
        v, why, _ = self.verdict(struct={"de": "ja", "kauf": "Ohne Kauf bestätigt", "konto": "ja"})
        self.assertEqual(why, ["Konto nötig"])

    def test_expired(self):
        d = details(terms="Wohnsitz in Deutschland. Kostenlos.")
        d["deadline"] = "2026-12-01"
        self.assertIn("abgelaufen", enrich.verdict(ITEM, d, TODAY)[1])


class Parsing(unittest.TestCase):
    def test_checker_block(self):
        page = ('<script type="application/ld+json">{"mainEntity":{"@type":"Offer","name":"Gewinnspiel: 2 Tickets","price":0,'
                '"validThrough":"2099-01-01T00:00:00.000Z","offeredBy":{"name":"Radio X"}}}</script>'
                '<p data-vorbei-live hidden>Dieses Gewinnspiel ist gerade zu Ende gegangen.</p><a href="/go/123/">Zur Teilnahme</a>')
        text = ("Auf einen Blick Preis 2 Tickets Teilnahme aus Deutschland ja · Österreich nein So machst du mit Formular "
                "Kauf Ohne Kauf bestätigt Newsletter nötig nein Konto nötig nein Wer bekommt deine Daten? Ampel Grün: Grün Anzeige Werbung")
        f = enrich.parse_checker(page, text)
        self.assertEqual((f["de"], f["weg"], f["konto"], f["news"], f["org"]), ("ja", "Formular", "nein", "nein", "Radio X"))
        self.assertTrue(f["kauf"].startswith("Ohne Kauf"))
        self.assertFalse(f["ended"])
        self.assertEqual(f["go"], "https://gewinnspielchecker.de/go/123/")

    def test_hidden_text_removed(self):
        self.assertNotIn("zu Ende", enrich.text_of('<p class="x" hidden>Dieses Gewinnspiel ist zu Ende gegangen.</p><p>Hallo Welt</p>'))

    def test_action_link_prefers_button_text(self):
        page = '<a href="https://facebook.com/x">Facebook</a><a href="https://www.marke.de/advent">Zum Gewinnspiel</a>'
        self.assertEqual(enrich.action_link(page, "https://www.4kleeblatt.de/x/"), "https://www.marke.de/advent")

    def test_terms_link_ignores_site_terms(self):
        page = '<a href="/nutzungsbedingungen/">Nutzungsbedingungen</a><a href="/teilnahmebedingungen-advent">Teilnahmebedingungen</a>'
        self.assertEqual(enrich.terms_link(page, "https://marke.de/a"), "https://marke.de/teilnahmebedingungen-advent")

    def test_value_and_category(self):
        self.assertEqual(enrich.money("Reisegutschein im Wert von 5.000 € gewinnen"), 5000)
        self.assertEqual(enrich.category("2x2 Tickets für das Konzert"), "Kultur & Events")
        self.assertEqual(enrich.category("Kreuzfahrt für zwei"), "Reisen, Urlaub & Hotel")

    def test_prize_from_title_and_summary(self):
        it = {"title": "outdoor Gewinnspiel: Daunenjacke Berghaus Theralite gewinnen",
              "summary": "Teilnahmeschluss 24.12.2026 · 1 × Berghaus Theralite Down Jacket (350 €)."}
        self.assertEqual(enrich.prize_of(it, {}), "Daunenjacke Berghaus Theralite – 1 × Berghaus Theralite Down Jacket (350 €)")
        self.assertIsNone(enrich.about_of(it))
        it2 = {"title": "HolidayCheck Adventskalender 2026 – 27 Traumreisen",
               "summary": "Beim HolidayCheck Adventskalender erwarten dich insgesamt 27 Reisegewinne. Öffne täglich ein Türchen … weiterlesen>>"}
        self.assertTrue(enrich.about_of(it2).startswith("Beim HolidayCheck"))
        self.assertNotIn("weiterlesen", enrich.about_of(it2))
        self.assertEqual(enrich.count_of(it2["title"]), 27)

    def test_place_only_for_tickets(self):
        self.assertEqual(enrich.place_of("10x4 Tickets für die Show in der Volksbühne Köln"), "Köln")
        self.assertEqual(enrich.place_of("2x2 Karten für Unheilig am 06.01. in Köln"), "Köln")
        self.assertIsNone(enrich.place_of("Reise nach Mallorca im Wert von 2.000 €"))
        self.assertIsNone(enrich.place_of("Tickets im Wert von 100 € aus der Region"))




class OrderTodoTest(unittest.TestCase):
    def test_deadline_first_then_newest_retries_last(self):
        c = lambda l, fs, dl=None: {"link": l, "first_seen": fs, "deadline": dl}  # noqa: E731
        cands = [c("a", "2026-12-10T00:00:00Z"), c("b", "2026-12-12T00:00:00Z"), c("c", "2026-12-09T00:00:00Z", "2026-12-20"),
                 c("d", "2026-12-08T00:00:00Z", "2026-12-18"), c("e", "2026-12-01T00:00:00Z")]
        cache = {"e": {"errors": ["x"], "read": [], "tries": 1}}
        self.assertEqual([x["link"] for x in enrich.order_todo(cands, cache)], ["d", "c", "b", "a", "e"])


class WeakOk(unittest.TestCase):
    def v(self, **kw):
        d = details(terms="", action=kw.pop("action", "Jetzt mitmachen."), **kw)
        d.update(https=True, imprint=True)
        d["ev"]["de"] = {"satz": "Wohnsitz in Deutschland", "aus": "Aktionsseite"}
        return enrich.verdict(ITEM, d, TODAY), d

    def test_weak_ok_without_free_evidence(self):
        (v, why, _), _ = self.v()
        self.assertEqual(v, "ok")
        self.assertEqual(why, [enrich.WEAK_NOTE])

    def test_no_weak_ok_without_imprint(self):
        (_, d) = self.v()
        d["imprint"] = False
        self.assertEqual(enrich.verdict(ITEM, d, TODAY)[0], "unklar")

    def test_no_weak_ok_with_purchase_or_phone_hint(self):
        for text in ("Teilnahme ist nur mit Kassenbon möglich.", "Telefonnummer ist Pflicht und anzugeben."):
            (v, _, _), _ = self.v(action=text)
            self.assertNotEqual(v, "ok", text)

    def test_card_marks_weak(self):
        (_, _, _), d = self.v()
        self.assertTrue(enrich.card(ITEM, d, TODAY)["schwach"])


class OrgMemory(unittest.TestCase):
    def cd(self, verdict="unklar", warn=None, org_url="https://x.de/a"):
        return {"verdict": verdict, "why": ["Kostenfreiheit nicht belegt"], "warn": warn or [], "org_url": org_url}

    def test_bad_org_becomes_raus(self):
        c = self.cd()
        o = {"seen": 6, "ok": 0, "raus": 6, "gruende": {"Konto nötig": 6}}
        self.assertTrue(enrich.apply_org_memory(c, o))
        self.assertEqual(c["verdict"], "raus")
        self.assertIn("Konto nötig", c["why"][0])
        self.assertTrue(c["aus_gedaechtnis"])

    def test_bad_org_needs_dominant_reason_and_no_ok(self):
        o = {"seen": 6, "ok": 0, "raus": 5, "gruende": {"Konto nötig": 2, "Social Media": 2, "Kauf nötig": 1}}
        self.assertFalse(enrich.apply_org_memory(self.cd(), o))
        o = {"seen": 6, "ok": 1, "raus": 5, "gruende": {"Konto nötig": 5}}
        self.assertFalse(enrich.apply_org_memory(self.cd(), o))
        o = {"seen": 2, "ok": 0, "raus": 2, "gruende": {"Konto nötig": 2}}
        self.assertFalse(enrich.apply_org_memory(self.cd(), o))

    def test_good_org_becomes_weak_ok(self):
        c = self.cd()
        self.assertTrue(enrich.apply_org_memory(c, {"seen": 7, "ok": 7, "raus": 0, "gruende": {}}))
        self.assertEqual((c["verdict"], c["schwach"]), ("ok", True))

    def test_good_org_not_with_warning_or_without_org_page(self):
        o = {"seen": 7, "ok": 7, "raus": 0, "gruende": {}}
        self.assertFalse(enrich.apply_org_memory(self.cd(warn=["Telefonnummer evtl. Pflicht"]), o))
        self.assertFalse(enrich.apply_org_memory(self.cd(org_url=None), o))

    def test_only_unclear_cards_change(self):
        for v in ("ok", "raus", "offen"):
            self.assertFalse(enrich.apply_org_memory(self.cd(verdict=v), {"seen": 6, "ok": 0, "raus": 6, "gruende": {"Konto nötig": 6}}))


class Rhythm(unittest.TestCase):
    def freq(self, terms):
        return enrich.card(ITEM, details(terms=terms), TODAY)

    def test_daily(self):
        c = self.freq("Du kannst einmal pro Tag teilnehmen.")
        self.assertEqual((c["freq"], c["freq_satz"]), ("täglich", "Du kannst einmal pro Tag teilnehmen."))

    def test_daily_beats_once(self):
        self.assertEqual(self.freq("Jede Person darf nur einmal teilnehmen. Einmal pro Tag ist eine Teilnahme möglich.")["freq"], "täglich")

    def test_weekly_and_once(self):
        self.assertEqual(self.freq("Einmal pro Woche kannst du teilnehmen.")["freq"], "wöchentlich")
        self.assertEqual(self.freq("Jede Person darf nur einmal teilnehmen.")["freq"], "einmalig")

    def test_unknown_and_no_belege_clutter(self):
        c = self.freq("Die Gewinner werden täglich per E-Mail benachrichtigt.")
        self.assertEqual(c["freq"], "unbekannt")
        self.assertFalse(any("freq_" in b for b in self.freq("Einmal pro Tag.")["belege"]))


class EffortTest(unittest.TestCase):
    def test_kronkorken(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Sammle fleißig Kronkorken und sende sie bis zum 31.12. an uns ein."), TODAY)
        self.assertEqual(v, "raus"); self.assertIn("Aufwand zu groß", why)

    def test_bewertung_ok_wenn_nicht_pflicht(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Wir freuen uns über deine Bewertung unseres Shops, sie ist aber keine Bedingung."), TODAY)
        self.assertNotIn("Aufwand zu groß", why)


class LokalTest(unittest.TestCase):
    def test_lokal_flag(self):
        d = details(terms="Teilnahmeberechtigt sind alle Personen mit Wohnsitz im Landkreis Harburg.")
        self.assertTrue(enrich.card(ITEM, d, TODAY)["lokal"])

    def test_deutschland_nicht_lokal(self):
        d = details(terms="Teilnahmeberechtigt sind alle Personen mit Wohnsitz in Deutschland.")
        self.assertFalse(enrich.card(ITEM, d, TODAY)["lokal"])


class TermsLink(unittest.TestCase):
    def test_is_terms_url(self):
        self.assertTrue(enrich.is_terms_url("https://x.de/pages/teilnahmebedingungen-gewinnspiel"))
        self.assertTrue(enrich.is_terms_url("https://x.de/aktion/frozen_terms/"))
        self.assertFalse(enrich.is_terms_url("https://x.de/gewinnspiel/adventskalender-2026"))

    def test_warnung(self):
        d = details(terms="Die Teilnahme ist kostenlos. Wohnsitz in Deutschland.")
        d["link_hinweis"] = "nur_bedingungen"
        v, why, warn = enrich.verdict(ITEM, d, TODAY)
        self.assertIn("Link führt nur zu den Teilnahmebedingungen", warn)
        self.assertNotEqual(v, "ok")


class AppOnly(unittest.TestCase):
    def test_nur_app_ist_raus(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Die Teilnahme am Gewinnspiel ist nur in der App möglich."), TODAY)
        self.assertEqual(v, "raus"); self.assertIn("Nur in der App", why)

    def test_app_oder_web_bleibt(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Die Teilnahme ist über die App oder über die Website möglich."), TODAY)
        self.assertNotIn("Nur in der App", why)


class CustomerOnly(unittest.TestCase):
    def test_zaehlerstand_is_raus(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Zur Teilnahme laden Sie ein Foto Ihres Zählerstands hoch."), TODAY)
        self.assertEqual(v, "raus")
        self.assertIn("Nur für Kunden", why)

    def test_customers_and_non_customers_ok(self):
        v, why, _w = enrich.verdict(ITEM, details(terms="Die Teilnahme ist kostenlos und steht Kunden und Nichtkunden offen. Wohnsitz in Deutschland."), TODAY)
        self.assertNotIn("Nur für Kunden", why)


class CompressedPagesTest(unittest.TestCase):
    """Manche Verlage liefern gzip, obwohl niemand darum gebeten hat (autozeitung, cosmopolitan …)."""
    def test_gzip_and_plain_bodies_are_readable(self):
        import gzip, zlib
        text = "<p>Teilnahmeberechtigt: Wohnsitz in Deutschland.</p>".encode()
        for body in (gzip.compress(text), text):
            self.assertEqual(enrich.unpack(body, ""), text)
        self.assertEqual(enrich.unpack(zlib.compress(text), "deflate"), text)

    def test_output_is_capped(self):
        import gzip
        self.assertEqual(len(enrich.unpack(gzip.compress(b"a" * (enrich.MAX_BYTES + 10)), "gzip")), enrich.MAX_BYTES)


class RereadGarbledTest(unittest.TestCase):
    def test_entry_with_unreadable_organizer_page_is_checked_again_once(self):
        garbled = {"org_url": "https://x.de/a", "title_org": None, "imprint": False, "privacy": False, "read": ["https://x.de/a"], "errors": []}
        fine = dict(garbled, title_org="Gewinnspiel", imprint=True)
        cands = [{"link": k, "first_seen": "2026-12-20T00:00:00Z"} for k in ("garbled", "fine", "done")]
        cache = {"garbled": garbled, "fine": fine, "done": dict(garbled, gz=1)}
        self.assertEqual([c["link"] for c in enrich.order_todo(cands, cache)], ["garbled"])


class NewsletterDoesNotBlockTest(unittest.TestCase):
    BASE = "Wohnsitz in Deutschland. Die Teilnahme ist kostenlos und unabhängig von einem Kauf."

    def test_organizer_newsletter_alone_stays_ok_and_keeps_the_hint(self):
        v, why, warn = enrich.verdict(ITEM, details(terms=self.BASE, struct={"news": "ja"}), TODAY)
        self.assertEqual(v, "ok", why)
        self.assertIn("Newsletter/Werbeeinwilligung evtl. Pflicht", warn)

    def test_third_party_advertising_still_needs_a_look(self):
        v, _why, warn = enrich.verdict(ITEM, details(terms=self.BASE + " Die Weitergabe Ihrer Daten an Dritte zu Werbezwecken gehört zur Teilnahme.", struct={"news": "ja"}), TODAY)
        self.assertIn("Datenweitergabe an Dritte zu Werbezwecken", warn)
        self.assertEqual(v, "unklar")

    def test_newsletter_of_partners_still_needs_a_look(self):
        v, _why, _warn = enrich.verdict(ITEM, details(terms=self.BASE + " Voraussetzung ist die Anmeldung zum Newsletter unserer Partner.", struct={}), TODAY)
        self.assertEqual(v, "unklar")


class PublisherWordingTest(unittest.TestCase):
    """Schreibweise der Verlagsseiten: „Wert(e): … (459,00 €). Endet am: 24. Januar 2027 …“."""
    PAGE = "Freue dich auf den Advent! Wert(e): KitchenAid (459,00 €). Endet am: 24. Januar 2027 um 23:59 Uhr. TEILNAHMEBEDINGUNGEN"

    def test_value_after_werte_label(self):
        self.assertEqual(enrich.money_page(self.PAGE), 459)

    def test_largest_of_several_listed_prizes_counts(self):
        self.assertEqual(enrich.money_page("Wert(e): Kochbuch (30,00 €), Küchenmaschine (1.299,00 €). Endet am: 1. März 2027"), 1299)

    def test_date_with_month_name_is_not_split_apart(self):
        dl, _satz = enrich.find_deadline([("Aktionsseite", self.PAGE)], date(2026, 12, 24))
        self.assertEqual(dl, "2027-01-24")

    def test_explicit_closing_date_beats_a_date_in_the_article(self):
        page = "Im Programm ist vom 19. bis zum 25. Oktober kaum etwas los. Teilnahmeschluss: 18.12.2026."
        self.assertEqual(enrich.find_deadline([("Aktionsseite", page)], date(2026, 12, 24))[0], "2026-12-18")

    def test_date_in_the_article_alone_is_no_closing_date(self):
        page = "Der Film ist seit 20. November und bis zum 26. Dezember in der Mediathek verfügbar."
        self.assertIsNone(enrich.find_deadline([("Aktionsseite", page)], date(2026, 12, 24))[0])

    def test_sentence_still_ends_after_a_year(self):
        self.assertEqual(len(enrich.sentences("Die Aktion läuft im Jahr 2026. Teilnehmen darf jede Person.")), 2)


class BackfillDeadlineTest(unittest.TestCase):
    def run_backfill(self, entry, page):
        orig = enrich.get
        enrich.get = lambda url: (url, page) if page else (None, "")
        try:
            cache = {"k": entry}
            enrich.backfill(cache, 10, time.time() + 60)
            return cache["k"]
        finally:
            enrich.get = orig

    def test_adds_missing_deadline_and_value(self):
        e = self.run_backfill({"org_url": "https://x.de/a", "checked": "2026-12-20T00:00Z", "bf": 7},
                              "<p>Wert(e): KitchenAid (459,00 €). Endet am: 24. Januar 2027 um 23:59 Uhr.</p>")
        self.assertEqual((e["deadline"], e["value_page"], e["bf"]), ("2027-01-24", 459, enrich.BF_VERSION))

    def test_unreachable_page_keeps_what_was_known(self):
        e = self.run_backfill({"org_url": "https://x.de/a", "bf": 7, "value_page": 500, "deadline": "2027-02-01"}, None)
        self.assertEqual((e["value_page"], e["deadline"]), (500, "2027-02-01"))


class TotalIsNotASinglePrizeTest(unittest.TestCase):
    """Die Summe aller Preise ist nicht der Wert eines Gewinns."""
    def test_totals_are_ignored(self):
        for text in ("Attraktive Gewinne im Gesamtwert von über 200.000 Euro warten auf Sie.",
                     "Mit Preisen im Wert von 40.000 € sowie einer VIP-Einladung.",
                     "Es winkt eine Gewinnsumme von 5.000 €.",
                     "Diese Förderung sind insgesamt 1.800 € Eigenbeitrag."):
            self.assertIsNone(enrich.money_page(text), text)
            self.assertIsNone(enrich.money(text), text)

    def test_single_prize_beside_a_total_counts(self):
        text = "Preise im Gesamtwert von 9.000 €. Hauptgewinn ist eine Reise im Wert von 2.500 €."
        self.assertEqual(enrich.money_page(text), 2500)
        self.assertEqual(enrich.money(text), 2500)

    def test_value_each_counts_even_after_insgesamt(self):
        text = "Insgesamt gibt es zehn Gutscheine im Wert von je 150 €."
        self.assertEqual(enrich.money_page(text), 150)
        self.assertEqual(enrich.money(text), 150)

    def test_total_of_a_single_prize_is_its_value(self):
        text = "Wir verlosen eine Nintendo Switch 2 + The Legend of Zelda. Gesamtwert: 559,98 €"
        self.assertEqual(enrich.money_page(text), 559)
        self.assertEqual(enrich.money(text), 559)

    def test_total_of_several_prizes_stays_ignored(self):
        for text in ("Wir verlosen fünf Wohlfühl-Sets. Gesamtwert: 299,70 €",
                     "Wir verlosen einen von 70 Gutscheinen. Gesamtwert: 15.000 €"):
            self.assertIsNone(enrich.money_page(text), text)

    def test_small_total_still_shows_a_small_prize(self):
        # Ist schon die Summe klein, ist es jeder einzelne Gewinn auch (100-€-Grenze).
        self.assertEqual(enrich.money("Buchpakete im Gesamtwert von 80 €."), 80)


if __name__ == "__main__":
    unittest.main()
