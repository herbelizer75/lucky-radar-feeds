"""Vorprüfung ohne KI: Detailseiten lesen, Regeln anwenden, Steckbriefe bauen.

Für jeden Kandidaten aus dem Vorfilter (einmal, Ergebnis wird zwischengespeichert):
  1. Detailseite der Fundstelle (Gewinnspiel-Verzeichnis) lesen,
  2. dem Link zur Aktion des Veranstalters folgen und diese Seite lesen,
  3. die Teilnahmebedingungen lesen, wenn sie verlinkt sind,
  4. aus allen Texten Fakten und Warnsignale per Regel ziehen, je mit dem belegenden Satz.

Ergebnis je Eintrag ist ein kompakter Steckbrief (data/cards.json) mit Urteil:
  "raus"    – ein harter Ausschluss ist belegt (Konto, Social Media, Kauf, nur AT/CH, beendet, abgelaufen)
  "ok"      – Veranstalterseite gelesen, Deutschland und Kostenfreiheit belegt, kein Warnsignal
  "unklar"  – alles andere; geht als „selbst prüfen“ ins Dashboard

Keine KI, keine personenbezogenen Daten, nur Python-Standardbibliothek. Es wird nichts ausgefüllt
oder abgeschickt: nur GET-Abrufe öffentlicher Seiten.
"""
import html
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prefilter  # noqa: E402

UA = "Mozilla/5.0 (compatible; LuckyRadar-Pruefer/1.0; privates Gewinnspiel-Dashboard, nur Lesen)"
TIMEOUT = 15
MAX_BYTES = 1_500_000
WORKERS = 6
HOST_GAP = 1.0          # Sekunden zwischen zwei Abrufen beim selben Host
SNIP = 220              # Zeichen je Beleg-Satz

AGGREGATORS = ("gewinnspielchecker.de", "4kleeblatt.de", "gewinnspielwelt.de", "gewinnspiellotse.de", "gewinnguide.de",
               "mydealz.de", "kostenlos.de", "gewinnspiel.de", "supergewinne.de", "mein-deal.com", "frizzgehtaus.de",
               "sensor-magazin.de", "awin1.com", "gewinnzeit.de", "12gewinn.de")
SKIP_HOSTS = re.compile(r"facebook|instagram|tiktok|twitter|x\.com|pinterest|whatsapp|wa\.me|t\.me|youtube|linkedin|xing|"
                        r"google|amazon|apple\.com|w3\.org|wordpress|gravatar|doubleclick|metropublisher|paypal|"
                        r"ebay|awin|adcell|tradedoubler|belboon|financeads|digidip|klarna|trustpilot", re.I)
ACTION_TEXT = re.compile(r"zum gewinnspiel|zur aktion|zur teilnahme|teilnehmen|mitmachen|offizielle|zum adventskalender|"
                         r"zur verlosung|jetzt gewinnen|hier geht|direkt zum|gewinnspiel öffnen|zum originalen?", re.I)
TERMS_TEXT = re.compile(r"teilnahmebedingung|gewinnspielbedingung|gewinnspielregeln|bedingungen (?:zum|des|für das) (?:gewinnspiel|adventskalender)", re.I)
TERMS_HREF = re.compile(r"teilnahmebeding|gewinnspielbeding|teilnahme-?bedingung|/tnb|conditions-of-participation", re.I)

_locks, _last = {}, {}
_glock = threading.Lock()


def host(url):
    h = urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def regdomain(url):
    parts = host(url).split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_aggregator(url):
    h = host(url)
    return any(h == a or h.endswith("." + a) for a in AGGREGATORS)


def get(url):
    """GET mit Höflichkeitsabstand je Host. Rückgabe (endgültige URL, HTML) oder (None, Fehlertext)."""
    h = host(url)
    with _glock:
        lock = _locks.setdefault(h, threading.Lock())
    with lock:
        wait = HOST_GAP - (time.monotonic() - _last.get(h, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8", "Accept-Language": "de-DE,de;q=0.9"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                ctype = r.headers.get("Content-Type", "")
                if "html" not in ctype and "text" not in ctype:
                    return None, f"kein HTML ({ctype[:40]})"
                raw = r.read(MAX_BYTES)
                cs = r.headers.get_content_charset() or "utf-8"
                return r.geturl(), raw.decode(cs, "replace")
        except urllib.error.HTTPError as e:
            return None, f"HTTP {e.code}"
        except Exception as e:  # Zeitüberschreitung, DNS, SSL …
            return None, f"{type(e).__name__}"
        finally:
            _last[h] = time.monotonic()


def text_of(page):
    page = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", page)
    page = re.sub(r"(?is)<!--.*?-->", " ", page)
    page = re.sub(r"(?is)<(p|div|span|section)\b[^>]*\shidden(?:\s|>|=)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?i)<(br|/p|/div|/li|/h\d|/tr|/section|/article)\b[^>]*>", ". ", page)
    t = html.unescape(re.sub(r"<[^>]+>", " ", page))
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"(?:\s*\.\s*){2,}", ". ", t).strip()


def links_of(page, base):
    out = []
    for m in re.finditer(r"(?is)<a\b([^>]*)>(.*?)</a>", page):
        hm = re.search(r"""href\s*=\s*["']([^"']+)["']""", m.group(1))
        if not hm or hm.group(1).startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        txt = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        title = re.search(r"""(?:title|aria-label)\s*=\s*["']([^"']+)["']""", m.group(1))
        out.append((urljoin(base, html.unescape(hm.group(1)).strip()), (txt or (title.group(1) if title else ""))[:120]))
    return out


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+(?=[A-ZÄÖÜ0-9„\"(])", text) if 15 < len(s.strip()) < 900]


def snip(s):
    s = s.strip()
    return s if len(s) <= SNIP else s[: SNIP - 1].rstrip() + "…"


# ---------- Regeln (Belegsatz wird mitgeliefert) ----------
R = lambda p: re.compile(p, re.I)  # noqa: E731
RULES = {
    "login": R(r"\b(?:registrierung|kundenkonto|nutzerkonto|benutzerkonto|account|kundenkarte|mitgliedschaft|log-?in|registrieren)\b[^.]{0,60}"
               r"\b(?:erforderlich|notwendig|voraussetzung|vorausgesetzt|benötigt|pflicht)\b"
               r"|(?:nur|ausschließlich) (?:für )?(?:registrierte|eingeloggte) (?:nutzer|mitglieder|kunden|teilnehmer)"
               r"|voraussetzung (?:für die teilnahme |zur teilnahme )?ist (?:eine|die|ein) (?:registrierung|(?:kunden|nutzer)?konto|mitgliedschaft)"
               r"|(?:logge dich ein|einloggen|registriere dich)[^.]{0,30}(?:um|und) (?:teilzunehmen|mitzumachen|mitspielen)"
               r"|teilnahme (?:ist )?(?:nur |ausschließlich )?(?:über|in|mit|via) (?:die|der|unsere[rnm]?) [\w-]{0,20}app\b"),
    "social": R(r"\b(?:kommentar\w*|kommentier\w*|folge[nt]?|abonnier\w*|markier\w*)\b[^.]{0,50}\b(?:instagram|facebook|tiktok|youtube|threads|reel|gewinnspiel-?post|kanal|profil|account)"
                r"|teilnahme (?:erfolgt )?(?:ausschließlich |nur )?(?:über|via|auf|bei) (?:instagram|facebook|tiktok|youtube)"
                r"|kommentar\w* unter[^.]{0,40}(?:beitrag|post|video|reel)"),
    "social_alt": R(r"(?:auch|alternativ) (?:ohne|per|über) (?:instagram|facebook|social|formular|e-?mail|post)"
                    r"|oder (?:über |per )?(?:das|ein|unser|dem|im)? ?[\w-]*formular|oder per e-?mail|e-?mail[- ]?adresse sowie|einsendungen an die[^.]{0,30}e-?mail"),
    "purchase": R(r"kassenbon|kaufbeleg|kaufnachweis|aktionscode|rechnungs?-?upload|mindesteinkauf|mindestbestellwert|mindestumsatz"
                  r"|(?:voraussetzung|bedingung) (?:für die teilnahme )?ist (?:der|ein) (?:kauf|erwerb|einkauf)"
                  r"|teilnahme (?:nur |ist nur )?(?:mit|nach|durch) (?:dem |einem )?(?:kauf|erwerb|einkauf)"),
    "free": R(r"(?:kein|ohne|nicht von einem) (?:kauf|warenerwerb|einkauf|erwerb)|unabhängig von (?:einem|dem) (?:kauf|erwerb|einkauf)"
              r"|teilnahme ist kostenlos|kostenlose teilnahme|kostenfrei|gebührenfrei|nicht vom erwerb"),
    "de": R(r"(?:wohnsitz|hauptwohnsitz|wohnhaft|ansässig|aufenthalt)[^.]{0,40}(?:in |der )?(?:deutschland|bundesrepublik)"
            r"|(?:deutschland|bundesrepublik)[^.]{0,30}(?:wohnsitz|wohnhaft|ansässig)|teilnahmeberechtigt sind[^.]{0,80}deutschland"),
    "atch_only": R(r"(?:nur|ausschließlich)[^.]{0,40}(?:wohnsitz|wohnhaft|aufenthalt)[^.]{0,20}in (?:österreich|der schweiz|liechtenstein)"
                   r"|(?:wohnsitz|wohnhaft) (?:in|im) (?:österreich|der schweiz)(?![^.]{0,40}deutschland)"),
    "ended": R(r"(?:gewinnspiel|aktion|verlosung|teilnahme)[^.]{0,30}(?:ist |sind )?(?:leider |bereits )?\b(?:beendet|abgelaufen|vorbei|geschlossen)\b"
               r"|zu ende gegangen|teilnahmeschluss ist (?:verstrichen|abgelaufen)|nicht mehr (?:möglich|teilnehmen)"),
    "phone_req": R(r"telefonnummer[^.]{0,40}(?:pflicht|erforderlich|zwingend|anzugeben)|(?:pflichtangaben|pflichtfelder|anzugeben sind)[^.]{0,120}telefon"),
    "news_req": R(r"(?:teilnahme|voraussetzung)[^.]{0,60}(?:setzt|erfordert|nur mit|nur bei|ist)[^.]{0,40}(?:newsletter|werbeeinwilligung|werbe-?einwilligung)"
                  r"|(?:newsletter|werbeeinwilligung)[^.]{0,40}(?:voraussetzung|pflicht|erforderlich)"),
    "third": R(r"(?:weitergabe|übermittl|weitergeleitet)[^.]{0,60}(?:an )?(?:dritte|partner|sponsoren)[^.]{0,40}(?:werbe|marketing|zwecke der werbung)"),
    "phone_call": R(r"(?:rufen sie|ruf|anrufen|wählen sie)[^.]{0,40}(?:\d{3,}|hotline|telefonnummer)|teilnahme (?:nur )?(?:per|über) telefon"),
    "post": R(r"(?:postkarte|per post|ausreichend frankiert)"),
    "email": R(r"(?:e-?mail|mail) (?:mit dem (?:betreff|stichwort|kennwort)|an [\w.+-]+@)|schickt? (?:uns )?eine (?:e-?mail|mail)"),
    "captcha": R(r"captcha|recaptcha|hcaptcha|friendly-?captcha"),
    "age": R(r"(?:vollendete[ns]?|mindestens|ab|das) (\d{2})\.? ?(?:lebensjahr|jahre)|volljährig"),
}
ORG = re.compile(r"(?:veranstalter|ausrichter|anbieter|durchgeführt von|verantwortlich)[^.:]{0,60}?(?:ist|sind|:)\s*(?:die |der |das )?"
                 r"([A-ZÄÖÜ0-9][\w&.,'’\- ]{1,80}?(?:GmbH(?: & Co\.? KG)?|AG|KGaA|KG|SE|e\.\s?V\.|UG(?: \(haftungsbeschränkt\))?|Ltd\.?|GbR|OHG|mbH|S\.A\.|B\.V\.))")
VALUE = re.compile(r"(?:im wert von|wert:?|gesamtwert von|à|je|über)?\s*(\d{1,3}(?:[.\s]\d{3})+|\d{2,6})(?:,\d{2})?\s?(?:€|euro\b|eur\b)", re.I)
COUNT = re.compile(r"\b(\d{1,4})\s?(?:x|×)\s?(?:\d\s?x\s?)?|\b(\d{1,4}) (?:mal|stück|exemplare|pakete|gutscheine|tickets|karten|sets|preise|gewinner)\b", re.I)

CATS = [
    ("Bargeld", r"\bbargeld|in bar\b|\bcash\b|geldgewinn|euro in bar|€ bar|geldpreis|überweisung"),
    ("Reisen, Urlaub & Hotel", r"reise|urlaub|hotel|kreuzfahrt|wellness|therme|übernachtung|städtetrip|wochenende in|flug|ferien"),
    ("Auto & Mobilität", r"\bauto\b|e-?bike|fahrrad|\bvw\b|bmw|audi|mercedes|opel|renault|fiat|hyundai|kia|skoda|toyota|tesla|cupra|testfahrt|elektroauto|roller|t-?roc|tiguan|id\.?\s?buzz"),
    ("Technik & Elektronik", r"iphone|smartphone|handy|samsung|pixel|fernseher|\btv\b|laptop|notebook|tablet|ipad|kamera|konsole|playstation|nintendo|xbox|kopfhörer|lautsprecher|soundbar|ssd|festplatte|fritz|drucker|smartwatch|beamer|staubsauger-roboter|tablet"),
    ("Einkaufsgutscheine", r"gutschein|einkaufsgutschein|shopping|wertgutschein|geschenkkarte"),
    ("Kulinarik & Restaurants", r"kaffee|restaurant|wein|sekt|bier|kochen|thermomix|küchenmaschine|kitchenaid|lebensmittel|schokolade|genuss|grillkurs|jahresvorrat|getränk"),
    ("Haus & Garten", r"garten|grill|möbel|haushalt|staubsauger|sauna|matratze|bett|küche|werkzeug|heimwerk|deko|lampe|dyson"),
    ("Kultur & Events", r"ticket|konzert|freikarte|eintrittskarte|karten für|theater|kino|festival|musical|show|meet ?& ?greet|lesung|ausstellung|oper"),
    ("Familienerlebnisse", r"familie|kinder|freizeitpark|zoo|lego|spielzeug|playmobil|tierpark|erlebnisbad|spiel\b|brettspiel"),
    ("Bücher & Medien", r"\bbuch|bücher|dvd|blu-?ray|\bcd\b|hörbuch|vinyl|zeitschrift|roman|abo\b|album"),
    ("Mode & Lifestyle", r"mode|jacke|schuhe|sneaker|uhr\b|schmuck|tasche|kleidung|outfit|sonnenbrille"),
    ("Outdoor & Wandern", r"outdoor|wandern|daunen|camping|\bski|rucksack|zelt|berg|klettern|schneeschuh"),
    ("Kosmetik & Pflege", r"kosmetik|pflege|parfum|parfüm|beauty|make-?up|haar|creme|duft"),
]


COND = re.compile(r"im falle|sofern|falls\b|soweit|bei gewinnspielen (?:auf|über|in)|(?:auf|über) (?:facebook|instagram)[^.]{0,30}veranstaltet|"
                  r"gelten (?:auch )?für[^.]{0,80}(?:facebook|instagram)|teilen-?menü|beitrag teilen|artikel (?:auf|teilen)|besonderheiten|bei einer teilnahme an einem|auf dem laufenden|keine [\w ]{0,20}(?:zu )?verpassen|folge uns auf:|"
                  r"(?:einem|jeweiligen|den|die) (?:facebook|instagram|tiktok|social[- ]media)[\w-]*(?:gewinnspiel|aktion|verlosung)", re.I)


NEG = re.compile(r"\b(?:keine?[rn]?|nicht|ohne)\b[^.]{0,40}(?:registrier|konto|account|login|anmeld)|"
                 r"(?:registrier|konto|account|login|anmeld)\w*[^.]{0,30}\b(?:nicht|kein)\w* (?:erforderlich|notwendig|nötig)|newsletter", re.I)
SOCIAL_TITLE = re.compile(r"(?:instagram|facebook|tiktok)[- ]?(?:gewinnspiel|verlosung|adventskalender|aktion)|\((?:[^)]*, )?instagram\)|per instagram", re.I)


def find_rule(name, texts):
    """Erster Treffer einer Regel in den Texten (Bedingungen zuerst). Rückgabe (Belegsatz, Quelle) oder None.
    Bedingte Klauseln („im Falle eines Facebook-Gewinnspiels …“) und Teilen-Knöpfe zählen für Konto/Social nicht."""
    rx = RULES[name]
    for label, text in texts:
        for s in sentences(text):
            if name in ("login", "social") and COND.search(s):
                continue
            if name == "login" and NEG.search(s):
                continue
            if name == "social" and re.search(r"nicht (?:über|per|via) (?:die )?kommentar|nicht (?:über|auf) (?:instagram|facebook|social)", s, re.I):
                continue
            if rx.search(s):
                return snip(s), label
    return None


def find_deadline(texts, seen_day):
    for _label, text in texts:
        for s in sentences(text):
            if re.search(r"teilnahmeschluss|einsendeschluss|endet|läuft bis|bis zum|bis einschließlich|bis (?:spätestens|\d)|teilnahme(?:zeitraum| ist)", s, re.I):
                dl = prefilter.find_deadline(s, seen_day)
                if dl:
                    return dl.isoformat(), snip(s)
    return None, None


def category(text):
    t = text.lower()
    for name, rx in CATS:
        if re.search(rx, t):
            return name
    return "Sonstiges"


def money(text):
    best = None
    for m in VALUE.finditer(text or ""):
        v = int(re.sub(r"[.\s]", "", m.group(1)))
        if 5 <= v <= 500000 and not (1990 <= v <= 2035 and not re.search(r"€|euro", m.group(0), re.I)):
            best = max(best or 0, v)
    return best


COUNT2 = re.compile(r"\b(\d{1,4})\s+(?:[\w-]+\s)?(?:gewinne|tagespreise|preise|reisegewinne|traumreisen|reisen|gewinnchancen|gutscheine|sachpreise)\b", re.I)


def count_of(text):
    m = COUNT.search(text or "") or COUNT2.search(text or "")
    if not m:
        return None
    n = int(m.group(1) or m.group(2))
    return n if 1 <= n <= 5000 else None


# ---------- Gewinn lesbar machen (ohne KI) ----------
TICKETS = re.compile(r"\b(?:tickets?|karten|freikarten|ehrenkarten|eintritt\w*|sitzplatzkarten|gästeliste|meet\s?&\s?greet|vip-tickets?)\b", re.I)
CAP = r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ]?[a-zäöüß]+)?"
PLACE = re.compile(r"\b(?:in|im|aus|nach)\s+(?:der\s+|dem\s+|den\s+)?((?:Bad\s|St\.\s)?" + CAP + r"(?:\s(?:am|an der|im)\s" + CAP + r")?)(?:\s(" + CAP + r"))?")
VENUE = re.compile(r"(?:halle|bühne|arena|theater|stadion|zentrum|haus|park|saal|kirche|oper|palast|forum|club|klub)$", re.I)
NOT_PLACE = {"Wert", "Höhe", "Advent", "Adventskalender", "Dezember", "Januar", "Februar", "November", "Kalender", "Rahmen",
             "Deutschland", "Österreich", "Europa", "Gold", "Silber", "Bar", "Form", "Summe", "Gesamtwert", "Türchen",
             "Gewinnspiel", "Weihnachten", "Kino", "Kinos", "Kinosaal", "Stream", "Livestream", "Familie", "Folge", "Staffel",
             "Hotel", "Urlaub", "Zeitraum", "Nikolaus", "Winter", "Sommer", "Frühjahr", "Herbst", "Kooperation", "Zusammenarbeit",
             "Region", "Nähe", "Umgebung", "Innenstadt", "Stadt", "Rahmen", "Wert", "Rahmenprogramm"}


def clean_title(t):
    t = re.sub(r"^\[[^\]]{1,30}\]\s*", "", t or "")
    t = re.sub(r"^[^:–]{2,45}?\bgewinnspiel(?:e)?\s*:\s*", "", t, flags=re.I)
    t = re.sub(r"\s+(?:jetzt\s+)?gewinnen[!.]?$", "", t, flags=re.I)
    return t.strip(" -–:") or (t or "")


def about_of(item):
    s = item.get("summary", "") or ""
    s = re.sub(r"\s*(?:…|\.\.\.)?\s*weiterlesen\s*>*.*$", "", s, flags=re.I | re.S)
    s = re.sub(r"\s*Der Beitrag .*$", "", s, flags=re.S)
    s = re.sub(r"^Teilnahmeschluss\s+[\d.]+\s*·\s*", "", s)
    s = re.sub(r"\s*Von [^.]{1,80}, Teilnahme bis [\d.]+\.?.*$", "", s, flags=re.S)
    s = re.sub(r"\s+", " ", s).strip()
    low, t = s.lower().rstrip(". "), clean_title(item.get("title", "")).lower()
    if not s or low in t or low in prize_of(item, {}).lower() or (low.startswith(t[:40]) and len(s) < len(t) + 40):
        return None
    if len(s) > 240:
        s = s[:240].rsplit(" ", 1)[0] + " …"
    return s


def prize_of(item, st):
    if st.get("prize"):
        return st["prize"]
    base = clean_title(item.get("title", ""))
    m = re.match(r"^Teilnahmeschluss\s+[\d.]+\s*·\s*(.+?)\.?$", (item.get("summary") or "").strip())
    if m and m.group(1).lower()[:20] not in base.lower():
        base = f"{base} – {m.group(1)}"
    return base[:200]


def place_of(text):
    """Ort einer Veranstaltung, wenn der Gewinn Tickets/Eintritt sind; sonst None."""
    if not TICKETS.search(text or ""):
        return None
    for m in PLACE.finditer(text):
        w = m.group(1)
        if VENUE.search(w) and m.group(2):
            w = m.group(2)
        if w.split()[0] not in NOT_PLACE and len(w) > 2:
            return w
    return None



# ---------- Fundstellen-Parser ----------
def parse_checker(page, text):
    """gewinnspielchecker.de liefert strukturierte Fakten (JSON-LD und „Auf einen Blick“)."""
    f = {}
    for m in re.finditer(r'(?s)<script type="application/ld\+json">(.*?)</script>', page):
        try:
            d = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        me = d.get("mainEntity") or {}
        if me.get("@type") == "Offer":
            f["deadline"] = (me.get("validThrough") or "")[:10] or None
            f["org"] = (me.get("offeredBy") or {}).get("name")
            f["prize"] = me.get("name", "").replace("Gewinnspiel: ", "")
            f["desc"] = me.get("description")
            if me.get("price") == 0:
                f["free"] = True
    blick = text[text.find("Auf einen Blick"):]
    blick = blick[: (blick.find(" Anzeige ") if " Anzeige " in blick else 1200)]
    g = lambda rx: (re.search(rx, blick) or [None, None])[1]  # noqa: E731
    f["de"] = g(r"Teilnahme aus Deutschland (ja|nein)")
    f["weg"] = g(r"So machst du mit (\w+)")
    f["kauf"] = g(r"Kauf (Ohne Kauf(?: bestätigt)?|Mit Kauf|Kassenbon[\w ]*|Kaufbeleg[\w ]*|[\w ]{3,30}?) (?:Newsletter|Konto|Mehrfach|Wer)")
    f["news"] = g(r"Newsletter nötig (ja|nein|unklar)")
    f["konto"] = "ja" if re.search(r"Voraussetzung Konto nötig|Konto nötig ja", blick) else g(r"Konto nötig (nein|ja)")
    f["mehrfach"] = g(r"Mehrfach teilnehmen ([^.]{2,40}?) (?:Wer|Ampel)")
    f["ampel"] = g(r"Ampel (Grün|Gelb|Rot|Offen)")
    q = re.search(r"Aus den Teilnahmebedingungen: „([^“]{10,400})“", blick)
    f["zitat"] = snip(q.group(1)) if q else None
    vt = None
    for m in re.finditer(r'"validThrough":"([^"]+)"', page):
        vt = m.group(1)
    if vt:
        try:
            f["ended"] = datetime.fromisoformat(vt.replace("Z", "+00:00")) < datetime.now(timezone.utc)
        except ValueError:
            pass
    go = re.search(r'href="(/go/\d+/?)"', page)
    f["go"] = urljoin("https://gewinnspielchecker.de/", go.group(1)) if go else None
    return f


def action_link(page, base):
    """Link von der Fundstelle zur Aktion des Veranstalters (oder interner Weiterleitungslink)."""
    best = None
    for href, txt in links_of(page, base):
        p = urlparse(href)
        if p.scheme not in ("http", "https"):
            continue
        redirect = re.search(r"/(?:go|goto|out|link|visit|weiter)/", p.path, re.I)
        external = not is_aggregator(href) and not SKIP_HOSTS.search(p.netloc)
        if ACTION_TEXT.search(txt) and (external or redirect):
            return href
        if external and best is None and re.search(r"gewinn|advent|aktion|verlos|kalender|promo", href, re.I):
            best = href
    return best


def terms_link(page, base, prefer_host=None):
    cands = []
    for href, txt in links_of(page, base):
        if urlparse(href).scheme not in ("http", "https") or SKIP_HOSTS.search(urlparse(href).netloc):
            continue
        if TERMS_HREF.search(href) or TERMS_TEXT.search(txt):
            score = 2 if TERMS_HREF.search(href) else 1
            if prefer_host and regdomain(href) == regdomain(prefer_host):
                score += 2
            if re.search(r"agb|allgemeine geschäft", txt + href, re.I) and not re.search(r"gewinn|teilnahme", txt + href, re.I):
                continue
            cands.append((score, href))
    return max(cands)[1] if cands else None


def core_of(text, title, st):
    """Nur der Teil der Fundstelle, der diese Aktion beschreibt: ab dem Titel, ohne Menü, Anzeigen und Nachbar-Einträge."""
    if st:  # gewinnspielchecker: der Block „Auf einen Blick“ bis zur Anzeige
        b = text[text.find("Auf einen Blick"):] if "Auf einen Blick" in text else ""
        return b.split(" Anzeige ")[0][:1500]
    key = re.sub(r"\s+", " ", title or "")[:40]
    i = text.find(key) if key else -1
    if i < 0:
        i = text.lower().find((title or "")[:25].lower()) if title else -1
    core = text[i:] if i >= 0 else text
    core = re.split(r"(?:Das könnte dich auch interessieren|Ähnliche Gewinnspiele|Weitere Gewinnspiele|Neueste Gewinnspiele|Kommentare?\b|Teile diesen)", core)[0]
    return re.sub(r"Anzeige[^.]{0,300}\.", " ", core)[:3000]


def has_link(page, rx):
    return any(re.search(rx, t + " " + h, re.I) for h, t in links_of(page, "https://x/"))


# ---------- Prüfung eines Eintrags ----------
def check(item, today):
    seen_day = datetime.fromisoformat(item["first_seen"].replace("Z", "+00:00")).date()
    res = {"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "read": [], "errors": []}
    agg_url, agg_page = get(item["link"])
    if not agg_url:
        res["errors"].append(f"Fundstelle: {agg_page}")
        agg_page, agg_text = "", ""
    else:
        agg_text = text_of(agg_page)
        res["read"].append(agg_url)
    st = {}
    if agg_page and "gewinnspielchecker.de" in host(item["link"]):
        st = parse_checker(agg_page, agg_text)
    res["struct"] = {k: v for k, v in st.items() if v not in (None, "", False) and k not in ("go", "desc")}

    # Aktion des Veranstalters: Weiterleitung auflösen, sonst Link aus der Fundstelle
    org_url = org_page = None
    target = st.get("go") or (action_link(agg_page, agg_url) if agg_page else None)
    if not agg_page or (agg_url and not is_aggregator(agg_url)):
        target = None  # Feed verlinkt direkt auf den Veranstalter
        if agg_url:
            org_url, org_page = agg_url, agg_page
    if target:
        u, p = get(target)
        if u and is_aggregator(u) and u != target:  # zweite Weiterleitungsstufe (Zwischenseite)
            nxt = action_link(p, u)
            if nxt:
                u, p = get(nxt)
        if u and not is_aggregator(u):
            org_url, org_page = u, p
            res["read"].append(u)
        elif not u:
            res["errors"].append(f"Aktion: {p}")
    org_text = text_of(org_page) if org_page else ""

    terms_url = terms_text = None
    t_link = (terms_link(org_page, org_url, org_url) if org_page else None) or (terms_link(agg_page, agg_url, org_url) if agg_page and org_url else None)
    if t_link and not is_aggregator(t_link):
        u, p = get(t_link)
        if u:
            terms_url, terms_text = u, text_of(p)
            res["read"].append(u)
        else:
            res["errors"].append(f"Bedingungen: {p}")
    if not terms_url and org_text and re.search(r"teilnahmebedingungen", org_text, re.I) and RULES["de"].search(org_text):
        terms_url, terms_text = org_url, org_text  # Bedingungen stehen auf der Aktionsseite selbst

    # Texte: Bedingungen > Aktionsseite > Fundstelle (die Fundstelle ohne Werbe- und Listenteile)
    agg_core = core_of(agg_text, item.get("title", ""), st)
    texts = [("Bedingungen", terms_text or ""), ("Aktionsseite", org_text[:20000]), ("Fundstelle", agg_core)]
    texts = [(lbl, t) for lbl, t in texts if t]
    ev = {}
    for name in RULES:
        hit = find_rule(name, texts)
        if hit:
            ev[name] = {"satz": hit[0], "aus": hit[1]}
    dl, dl_s = find_deadline(texts, seen_day)
    om = ORG.search(" ".join(t for _l, t in texts[:2]))

    res.update({
        "org_url": org_url, "terms_url": terms_url, "ev": ev,
        "deadline": st.get("deadline") or dl or item.get("deadline"), "deadline_satz": dl_s,
        "org_name": (om.group(1).strip(" ,.") if om else None) or st.get("org"),
        "imprint": bool(org_page and has_link(org_page, r"impressum|imprint")),
        "privacy": bool(org_page and has_link(org_page, r"datenschutz|privacy")),
        "https": bool(org_url and org_url.startswith("https://")),
        "form": bool(org_page and re.search(r"(?is)<form\b.*?(?:type=[\"']?email|name=[\"'][^\"']*mail)", org_page)),
        "phone_field": bool(org_page and re.search(r"(?is)<input\b(?=[^>]*\brequired\b)[^>]*(?:tel|phone|telefon)[^>]*>", org_page)),
        "title_org": org_page and (re.search(r"(?is)<title[^>]*>(.*?)</title>", org_page) or [None, None])[1],
    })
    if res["title_org"]:
        res["title_org"] = snip(html.unescape(re.sub(r"\s+", " ", res["title_org"])))[:120]
    return res


WEAK_NOTE = "Kostenfreiheit nicht ausdrücklich belegt (kein Kauf-Hinweis gefunden)"


def weak_ok(d, ev, st, warn, de_ok, free_ok):
    """„ok (schwach)“: Veranstalterseite gelesen, https, Impressum, Teilnahme aus Deutschland belegt oder .de-Domain,
    kein Warnsignal und nirgends ein Hinweis auf Kauf, Konto, Social Media oder Telefon. Nur die ausdrückliche
    Kostenfreiheit fehlt (vereinbart 2026-12-16: mutiger vorgehen, damit „unklar“ kleiner wird)."""
    if free_ok or warn or not (d.get("org_url") and d.get("https") and d.get("imprint")):
        return False
    if st.get("konto") == "unklar" or any(k in ev for k in ("purchase", "login", "social", "phone_call", "phone_req", "news_req", "third")):
        return False
    return de_ok or regdomain(d["org_url"]).endswith(".de")


def verdict(item, d, today):
    """Urteil nach festen Regeln. Harte Ausschlüsse nur mit Beleg."""
    st, ev = d.get("struct", {}), d.get("ev", {})
    hard, warn = [], []
    strong = lambda k: k in ev and ev[k]["aus"] != "Fundstelle"  # noqa: E731
    for k, t in (("login", "Fundstelle nennt evtl. Konto"), ("social", "Fundstelle nennt evtl. Social Media"), ("purchase", "Fundstelle nennt evtl. Kauf")):
        if k in ev and not strong(k):
            warn.append(t)
    if st.get("konto") == "ja" or strong("login"):
        hard.append("Konto nötig")
    if SOCIAL_TITLE.search(f"{item.get('title', '')} {d.get('title_org') or ''}") and "social_alt" not in ev:
        hard.append("Social Media")
    elif strong("social") and "social_alt" not in ev and not (ev["social"]["aus"] == "Bedingungen" and st.get("weg") in ("Formular", "Quiz", "Mail")):
        hard.append("Social Media")
    kauf = (st.get("kauf") or "").lower()
    if ("kassenbon" in kauf or "kaufbeleg" in kauf or kauf.startswith("mit kauf")) or (strong("purchase") and "free" not in ev and not kauf.startswith("ohne")):
        hard.append("Kauf nötig")
    if st.get("de") == "nein" or (strong("atch_only") and "de" not in ev):
        hard.append("nicht aus Deutschland")
    if st.get("ended") or ("ended" in ev and ev["ended"]["aus"] == "Aktionsseite" and d.get("terms_url") != d.get("org_url")):
        hard.append("beendet")
    dl = d.get("deadline")
    if dl and dl < today.isoformat():
        hard.append("abgelaufen")
    if strong("phone_call") and not d.get("form") and st.get("weg") not in ("Formular", "Quiz", "Mail"):
        warn.append("Teilnahme evtl. nur telefonisch")
    if "phone_req" in ev or d.get("phone_field"):
        warn.append("Telefonnummer evtl. Pflicht")
    if strong("news_req") or st.get("news") == "ja":
        warn.append("Newsletter/Werbeeinwilligung evtl. Pflicht")
    if "third" in ev:
        warn.append("Datenweitergabe an Dritte zu Werbezwecken")
    if st.get("weg") == "Kommentar":
        warn.append("Teilnahme per Kommentar")
    if hard:
        return "raus", hard, warn
    de_ok = st.get("de") == "ja" or "de" in ev
    free_ok = kauf.startswith("ohne") or "free" in ev or st.get("free")
    if d.get("org_url") and de_ok and free_ok and not warn and st.get("konto") != "unklar":
        return "ok", [], warn
    if weak_ok(d, ev, st, warn, de_ok, free_ok):
        return "ok", [WEAK_NOTE], warn
    why = []
    if not d.get("org_url"):
        why.append("Veranstalterseite nicht gelesen")
    if not de_ok:
        why.append("Teilnahme aus Deutschland nicht belegt")
    if not free_ok:
        why.append("Kostenfreiheit nicht belegt")
    if not why:
        why.append("Hinweise prüfen")
    return "unklar", why, warn


ORG_MIN = 3          # so viele gleichartige Urteile braucht das Gedächtnis, bevor es mitentscheidet
ORG_SHARE = 0.8      # so groß muss der Anteil des häufigsten Ausschlussgrunds sein


def apply_org_memory(cd, o):
    """Veranstalter-Gedächtnis (Urteile der letzten 21 Tage aus orgs.json) für Karten mit Urteil „unklar“:
      - Veranstalter mit mindestens ORG_MIN Ausschlüssen, nie „ok“ und einem klar vorherrschenden Grund -> „raus“;
      - Veranstalter mit mindestens ORG_MIN „ok“ und nie „raus“, Karte ohne Warnsignal und mit gelesener Veranstalterseite -> „ok“.
    Solche Karten tragen aus_gedaechtnis=True und zählen nicht wieder ins Gedächtnis (kein Selbstverstärken).
    Rückgabe: True, wenn das Urteil geändert wurde."""
    if not o or cd.get("verdict") != "unklar":
        return False
    if o["raus"] >= ORG_MIN and o["ok"] == 0 and o.get("gruende"):
        grund, n = max(o["gruende"].items(), key=lambda kv: kv[1])
        if n / o["raus"] >= ORG_SHARE:
            cd.update(verdict="raus", why=[f"Veranstalter bekannt: {grund} ({n} von {o['seen']} Aktionen)"], aus_gedaechtnis=True)
            return True
    if o["ok"] >= ORG_MIN and o["raus"] == 0 and not cd.get("warn") and cd.get("org_url"):
        cd.update(verdict="ok", why=[f"Veranstalter bewährt ({o['ok']} von {o['seen']} Aktionen unauffällig)"], schwach=True, aus_gedaechtnis=True)
        return True
    return False


def card(item, d, today):
    v, why, warn = verdict(item, d, today)
    st = d.get("struct", {})
    prize = prize_of(item, st)
    about = about_of(item)
    text = f"{item['title']} {item.get('summary', '')} {st.get('prize', '')}"
    ev = d.get("ev", {})
    method = {"Formular": "webformular", "Quiz": "webformular", "Mail": "email", "Post": "post", "Telefon": "telefon",
              "Kommentar": "sonstiges"}.get(st.get("weg") or "", None)
    if not method:
        method = "email" if "email" in ev and not d.get("form") else "post" if "post" in ev and not d.get("form") else \
            "telefon" if "phone_call" in ev and not d.get("form") else "webformular" if d.get("form") else None
    age = None
    if "age" in ev:
        m = re.search(r"(\d{2})", ev["age"]["satz"])
        age = int(m.group(1)) if m and 14 <= int(m.group(1)) <= 21 else 18
    return {
        "link": item["link"], "source": item["source"], "first_seen": item["first_seen"], "title": item["title"],
        "summary": item.get("summary", "")[:220], "also": [a["link"] for a in item.get("also", [])],
        "flags": item.get("flags", []), "verdict": v, "why": why, "warn": warn, "schwach": WEAK_NOTE in why,
        "org": d.get("org_name"), "org_url": d.get("org_url"), "terms_url": d.get("terms_url"),
        "domain": regdomain(d["org_url"]) if d.get("org_url") else None, "page_title": d.get("title_org"),
        "prize": prize, "cat": category(text), "value": money(text), "count": count_of(prize) or count_of(f"{item['title']} {item.get('summary', '')}"),
        "about": about, "ort": place_of(f"{item['title']} {item.get('summary', '')}"),
        "deadline": d.get("deadline"), "method": method, "minAge": age,
        "de": "ja" if (st.get("de") == "ja" or "de" in ev) else "nein" if st.get("de") == "nein" else "unbekannt",
        "kauf": "nein" if ((st.get("kauf") or "").lower().startswith("ohne") or "free" in ev or st.get("free")) else
                "ja" if "Kauf nötig" in why else "unbekannt",
        "news": "ja" if ("news_req" in ev or st.get("news") == "ja") else "nein" if st.get("news") == "nein" else "unbekannt",
        "konto": "ja" if (st.get("konto") == "ja" or "login" in ev) else "nein" if st.get("konto") == "nein" else "unbekannt",
        "captcha": "ja" if "captcha" in ev else "unbekannt",
        "checks": {"imprint": d.get("imprint"), "privacy": d.get("privacy"), "https": d.get("https"), "terms": bool(d.get("terms_url"))},
        "ampel": st.get("ampel"), "mehrfach": st.get("mehrfach"),
        "belege": ([f"Verzeichnis: {st['zitat']}"] if st.get("zitat") else [])
                  + [f"{k} ({e['aus']}): {e['satz']}" for k, e in ev.items() if k not in ("free", "de", "age", "captcha")][:4]
                  + ([f"Frist: {d['deadline_satz']}"] if d.get("deadline_satz") else []),
        "read": d.get("read", []), "errors": d.get("errors", []), "checked": d.get("checked"),
    }


def order_todo(cands, cache):
    """Noch ungeprüfte Kandidaten in Prüf-Reihenfolge: zuerst neue (nie geprüft), davon die mit der
    nächsten Frist zuerst, dann neueste zuerst; Wiederholungen fehlgeschlagener Prüfungen kommen zuletzt."""
    fresh = [c for c in cands if c["link"] not in cache]
    retry = [c for c in cands if c["link"] in cache and cache[c["link"]].get("errors") and not cache[c["link"]].get("read")
             and cache[c["link"]].get("tries", 1) < 3]
    # stabil sortieren: erst nach Aktualität (neueste zuerst), dann nach Frist (früheste zuerst, ohne Frist ans Ende)
    fresh.sort(key=lambda c: c["first_seen"], reverse=True)
    fresh.sort(key=lambda c: c.get("deadline") or "9999-12-31")
    return fresh + retry


def run(cands, cache, today, budget, deadline_ts):
    """Prüft bis zu `budget` noch ungeprüfte Kandidaten (neueste zuerst) bis zur Zeitgrenze."""
    todo = order_todo(cands, cache)[:budget]
    done = 0

    def work(c):
        if time.time() > deadline_ts:
            return c, None
        try:
            return c, check(c, today)
        except Exception as e:  # ein kaputter Eintrag darf den Lauf nicht stoppen
            return c, {"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "read": [], "errors": [f"Fehler: {type(e).__name__}"]}

    with ThreadPoolExecutor(WORKERS) as ex:
        for c, d in ex.map(work, todo):
            if d is None:
                continue
            if c["link"] in cache and not cache[c["link"]].get("read"):
                d["tries"] = cache[c["link"]].get("tries", 1) + 1
            cache[c["link"]] = d
            done += 1
    return done, len(todo)


if __name__ == "__main__":  # Einzeltest: python enrich.py <url> [quelle]
    sys.stdout.reconfigure(encoding="utf-8")
    it = {"link": sys.argv[1], "source": sys.argv[2] if len(sys.argv) > 2 else "test", "title": "", "summary": "",
          "first_seen": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    d = check(it, date.today())
    print(json.dumps(card(it, d, date.today()), ensure_ascii=False, indent=1))
