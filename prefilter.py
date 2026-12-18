"""Vorfilter ohne KI: Frist erkennen, Offensichtliches aussortieren, Dubletten zusammenfassen.

Bewusst vorsichtig: lieber ein Eintrag zu viel an die Recherche als ein gutes Gewinnspiel weg.
Unklare Fälle (Region, Newsletter) werden nur markiert, nicht aussortiert.
Konto/Registrierung/App-Pflicht und Teilnahme über Social Media werden aussortiert (Wunsch des Nutzers).
"""
import re
import unicodedata
from datetime import date, datetime

import topics

# Quellen, deren Feed auch Nicht-Gewinnspiele enthält: dort nur Einträge mit Gewinnspiel-Wort behalten.
NEEDS_KEYWORD = {"Veranstalter-Beobachtung", "kostenlos.de", "kostenlos.de Liste", "Region: sensor Mainz/Wiesbaden", "mydealz Gruppe Gewinnspiele"}
GIVEAWAY_WORDS = re.compile(r"gewinn|verlos|glücks?rad|preisausschreiben|adventskalender|adventkalender|türchen|tickets? zu|freikarten", re.I)

EXCLUDE = [
    ("nur Kunden/Mitglieder", re.compile(
        r"\bnur (?:für )?(?:bestands)?(?:kunden|mitglieder|abonnenten|abonnent\*innen|karteninhaber)"
        r"|\(nur (?:kunden|mitglieder)|nur mit (?:kundenkonto|kundenkarte)|für (?:kunden|mitglieder) der (?:bank|sparkasse|volksbank|raiffeisen)", re.I)),
    ("nur Österreich/Schweiz", re.compile(
        r"\bnur (?:in|für|aus) (?:österreich|der schweiz|ch\b|at\b)|wohnsitz in (?:österreich|der schweiz)"
        r"|teilnahme (?:nur )?(?:ab|aus) (?:österreich|der schweiz)|\b(?:at|ch)[ -]only\b", re.I)),
    ("Kauf/Kassenbon nötig", re.compile(
        r"kassenbon|kaufbeleg|kaufnachweis|aktionscode|\bkauf (?:ist )?erforderlich|kaufpflicht(?!: nein)|\bmit kauf\b"
        r"|beim kauf (?:eines|einer|von)|nach dem kauf|produktkauf", re.I)),
    ("Glücksspiel/Lotterie", re.compile(r"\blotterie|\blos(?:e)? kaufen|sportwette|casino|kostenpflichtige hotline|0137|mehrwertnummer", re.I)),
]
# Wunsch des Nutzers: Aktionen mit Konto/Registrierung/App-Pflicht und Social-Media-Teilnahme gar nicht erst aufnehmen.
EXCLUDE.append(("Konto/Registrierung nötig", re.compile(
    r"(?<!ohne )(?<!nicht )(?<!keine )registrier|\bkonto\b|kundenkonto|einlogg|\blog-?in\b"
    r"|app herunterladen|in der [\w-]*app\b|app-adventskalender|banking-app", re.I)))
SOCIAL = re.compile(
    r"\b(?:auf|über|via|bei) (?:instagram|facebook|tiktok|youtube|threads)|facebook-seite|instagram-(?:seite|account|profil|post|beitrag|kanal)"
    r"|\bkommentier|\bliken?\b|folge(?:n|t)? (?:uns|dem|der)", re.I)
SOCIAL_ALT = re.compile(r"auch ohne (?:instagram|facebook|social)|alternativ (?:per|über) (?:formular|e-?mail|website|post)", re.I)

NOT_GIVEAWAY = [
    ("Diskussionsbeitrag", re.compile(r"\?\s*$")),
]

STOP = set("""gewinnspiel gewinnspiele gewinnen gewinne gewinn verlosung verlost verlosen der die das den dem des und oder mit
im in beim bei von vom zu zum zur für fur fuer ein eine einen einem einer auf an als auch aus jetzt noch neu neue jede jeden
jeder woche tolle tollen preise preis attraktive spannenden spannende sowie bis über uber ab je
""".split())

DATE_FULL = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
DATE_NOYEAR = re.compile(r"(?:bis(?: zum)?|schluss|einsendeschluss|teilnahmeschluss|endet am|ende)\s*:?\s*(\d{1,2})\.(\d{1,2})\.(?!\d)", re.I)
DATE_TEXT = re.compile(r"(?:bis(?: zum)?|schluss|endet am)\s*:?\s*(\d{1,2})\.\s*(januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember)\s*(\d{4})?", re.I)
MONTHS = {m: i for i, m in enumerate("januar februar märz april mai juni juli august september oktober november dezember".split(), 1)}
DEADLINE_HINT = re.compile(r"bis|schluss|endet|teilnahme|mitmachen", re.I)


def _mk(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_deadline(text, seen_day):
    """Teilnahmeschluss aus Titel/Kurztext; Jahr fehlt -> nächstes passendes Datum ab dem Fund."""
    text = text or ""
    for m in DATE_TEXT.finditer(text):
        y = int(m.group(3)) if m.group(3) else None
        dt = _mk(y or seen_day.year, MONTHS[m.group(2).lower()], int(m.group(1)))
        if dt and not y and (seen_day - dt).days > 7:
            dt = _mk(dt.year + 1, dt.month, dt.day)
        if dt:
            return dt
    for m in DATE_NOYEAR.finditer(text):
        dt = _mk(seen_day.year, int(m.group(2)), int(m.group(1)))
        if dt and (seen_day - dt).days > 7:
            dt = _mk(dt.year + 1, dt.month, dt.day)
        if dt:
            return dt
    if DEADLINE_HINT.search(text):
        found = [_mk(int(y), int(mo), int(d)) for d, mo, y in DATE_FULL.findall(text)]
        found = [f for f in found if f]
        if found:
            return max(found)  # bei "vom 1. bis 24.12.2026" zählt das Ende
    return None


def tokens(title):
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", t)
    return [w for w in words if w not in STOP and not re.fullmatch(r"20\d\d|\d", w)]


def is_dup(a, b):
    """Gleicher erster Begriff (meist die Marke) und der kürzere Titel steckt fast ganz im längeren."""
    if not a or not b or a[0] != b[0]:
        return False
    sa, sb = set(a), set(b)
    na, nb = {w for w in sa if w.isdigit()}, {w for w in sb if w.isdigit()}
    if na and nb and na != nb:  # "400 Euro" und "750 Euro" sind zwei Aktionen
        return False
    small = min(len(sa), len(sb))
    return small >= 2 and len(sa & sb) / small >= 0.8


def apply(items, today=None, topic_cfg=None):
    """Setzt je Eintrag deadline, excluded (Grund oder None), dup_of, also, flags. Gibt Statistik zurück."""
    today = today or datetime.utcnow().date()
    topic_cfg = topic_cfg or topics.load()
    stats = {"kept": 0, "duplicates": 0, "excluded": {},
             "topics": {"mode": topic_cfg["mode"], "drop": {}, "konflikt": 0, "kalender": 0}}
    kept = []
    for it in sorted(items, key=lambda x: (x["first_seen"], x["link"])):
        text = f"{it['title']} {it.get('summary', '')}"
        seen_day = datetime.fromisoformat(it["first_seen"].replace("Z", "+00:00")).date()
        dl = find_deadline(text, seen_day)
        it["deadline"] = dl.isoformat() if dl else None
        it["excluded"], it["dup_of"] = None, None
        it.pop("also", None)
        it.pop("topic_drop", None)
        flags = []
        if re.search(r"newsletter", text, re.I):
            flags.append("newsletter")
        if re.search(r"nur für (?:bürger|einwohner|bewohner)|aus der region|abholung vor ort|vor ort abzuholen", text, re.I):
            flags.append("regional")
        it["flags"] = flags

        reason = None
        if dl and dl < today:
            reason = "abgelaufen"
        elif it["source"] in NEEDS_KEYWORD and not GIVEAWAY_WORDS.search(text):
            reason = "kein Gewinnspiel"
        else:
            for name, rx in NOT_GIVEAWAY + EXCLUDE:
                if rx.search(text):
                    reason = name
                    break
            if not reason and SOCIAL.search(text) and not SOCIAL_ALT.search(text):
                reason = "Social-Media-Teilnahme"
        if not reason:
            ta = topics.assess(text, topic_cfg)
            if ta["form"] == "kalender" and ta["raus"] and not ta["will"]:
                stats["topics"]["kalender"] += 1
            if ta["konflikt"]:
                flags.append("thema_konflikt")
                stats["topics"]["konflikt"] += 1
            if ta["drop"]:
                stats["topics"]["drop"][ta["drop"]] = stats["topics"]["drop"].get(ta["drop"], 0) + 1
                if topic_cfg["mode"] == "live":
                    reason = f"Thema: {ta['drop']}"
                else:
                    it["topic_drop"] = ta["drop"]
        if reason:
            it["excluded"] = reason
            stats["excluded"][reason] = stats["excluded"].get(reason, 0) + 1
            continue

        tk = tokens(it["title"])
        it["_tk"] = tk
        canon = next((k for k in kept if is_dup(tk, k["_tk"])), None)
        if canon:
            it["dup_of"] = canon["link"]
            canon.setdefault("also", []).append({"source": it["source"], "link": it["link"]})
            if not canon.get("deadline") and it["deadline"]:
                canon["deadline"] = it["deadline"]
            stats["duplicates"] += 1
            continue
        kept.append(it)
    for it in items:
        it.pop("_tk", None)
    stats["kept"] = len(kept)
    return stats
