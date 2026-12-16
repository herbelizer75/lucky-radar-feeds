"""Liest aus dem HTML einer Aktionsseite, wie die Teilnahme aussieht (nur Lesen, nichts wird ausgefüllt oder gesendet).

scan(html, base_url) -> {"felder": [...], "pflicht": n, "checkboxen": [...], "upload": bool, "frage": str|None,
                         "optionen": [...], "embed": host|None, "embed_url": url|None, "aufwand": "gering|mittel|hoch"} oder None,
wenn weder ein Formular noch ein eingebettetes Formular erkennbar ist (z. B. wenn die Seite es per Skript nachlädt).
"""
import html as _html
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

EMBED_HOSTS = re.compile(r"typeform\.com|forms\.gle|docs\.google\.com/forms|jotform\.|wufoo\.|surveymonkey\.|gleam\.io|woobox\.com|"
                         r"rafflecopter\.com|viralsweep\.com|shortstack\.com|heyflow\.|tally\.so|cognitoforms\.|formstack\.|"
                         r"gewinnspiel-baukasten|promo-?pilot|easypromos\.com|wishpond\.com|playbuzz\.", re.I)
TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|yclid|_hsenc|_hsmi|ref|ref_src|campaign|cmpid|wt_mc|"
                      r"ns_.*|piwik_.*|pk_.*|at_.*|adobe_mc)$", re.I)

KINDS = [  # (Feld, Muster auf Name/Label/Platzhalter/Typ)
    ("email", r"e-?mail|mail"), ("telefon", r"\btel|phone|handy|mobil|rufnummer"),
    ("geburtsdatum", r"geburt|birth|alter\b|\bdob\b"), ("anrede", r"anrede|salutation|\bherr\b|\bfrau\b|geschlecht|gender"),
    ("vorname", r"vorname|first.?name|given"), ("nachname", r"nachname|familienname|last.?name|surname|family"),
    ("name", r"^name$|\bname\b|vollst"), ("strasse", r"stra(?:ß|ss)e|street|adresse|address|hausnummer"),
    ("plz", r"\bplz\b|postleitzahl|postal|zip"), ("ort", r"\bort\b|stadt|city|wohnort"), ("land", r"\bland\b|country"),
    ("datei", r"\bfile\b|upload|beleg|kassenbon|bon\b|foto"), ("nachricht", r"nachricht|message|kommentar|begründung|text"),
]
CONSENT_NEWS = re.compile(r"newsletter|werbe|marketing|informier|angebote|e-?mail.{0,30}(?:erhalten|zusenden)|einwillig", re.I)
SEARCH = re.compile(r"search|suche|suchen|s\b|q\b|query", re.I)


class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.cur, self.labels, self.embeds = [], None, {}, []
        self._label_for, self._label_txt, self._in_label = None, [], False
        self._txt = []
        self._pending_input = None  # Checkbox ohne for-Label: Text direkt dahinter

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self.cur = {"role": a.get("role", ""), "id": a.get("id", ""), "action": a.get("action", ""), "fields": [], "selects": {}, "textareas": 0}
            self.forms.append(self.cur)
        elif tag in ("iframe", "script") and a.get("src") and EMBED_HOSTS.search(a["src"]):
            self.embeds.append(a["src"] if tag == "iframe" else None)
            if tag == "script":
                self.embeds.pop()
        elif tag == "label":
            self._in_label, self._label_for, self._label_txt = True, a.get("for"), []
        elif tag in ("input", "select", "textarea") and self.cur is not None:
            f = {"tag": tag, "type": (a.get("type") or ("text" if tag == "input" else tag)).lower(), "name": a.get("name", ""), "id": a.get("id", ""),
                 "ph": a.get("placeholder", ""), "aria": a.get("aria-label", ""),
                 "req": "required" in a or a.get("aria-required") == "true", "label": "", "options": []}
            if f["type"] in ("hidden", "submit", "button", "image", "reset"):
                return
            self.cur["fields"].append(f)
            self._pending_input = f if f["type"] in ("checkbox", "radio") else None
        elif tag == "option" and self.cur and self.cur["fields"] and self.cur["fields"][-1]["tag"] == "select":
            self._opt = True

    def handle_endtag(self, tag):
        if tag == "label":
            txt = re.sub(r"\s+", " ", "".join(self._label_txt)).strip()
            if self._label_for and txt:
                self.labels[self._label_for] = txt
            elif txt and self.cur and self.cur["fields"] and not self.cur["fields"][-1]["label"]:
                self.cur["fields"][-1]["label"] = txt  # Eingabefeld steckt im Label
            self._in_label = False
        elif tag == "form":
            self.cur = None

    def handle_data(self, data):
        if self._in_label:
            self._label_txt.append(data)
        elif self._pending_input is not None and data.strip():
            if not self._pending_input["label"]:
                self._pending_input["label"] = re.sub(r"\s+", " ", data).strip()
            self._pending_input = None
        if self.cur and self.cur["fields"] and self.cur["fields"][-1]["tag"] == "select" and data.strip() and getattr(self, "_opt", False):
            self.cur["fields"][-1]["options"].append(data.strip()[:60])
            self._opt = False


def kind_of(f):
    if f["type"] == "email":
        return "email"
    if f["type"] == "tel":
        return "telefon"
    if f["type"] == "file":
        return "datei"
    if f["type"] == "date":
        return "geburtsdatum"
    if f["tag"] == "textarea":
        return "nachricht"
    hay = " ".join((f["name"], f["id"], f["ph"], f["aria"], f["label"])).lower()
    for kind, rx in KINDS:
        if re.search(rx, hay):
            return kind
    return "text"


def clean_url(url):
    """Entfernt Tracking-Parameter; der Rest der Adresse bleibt unverändert."""
    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urlunparse(p._replace(query=urlencode(q)))


def scan(page, base=""):
    if not page:
        return None
    p = _P()
    try:
        p.feed(page)
    except Exception:  # kaputtes HTML darf den Lauf nicht stoppen
        return None
    best = None
    for form in p.forms:
        fields = []
        for f in form["fields"]:
            f["label"] = f["label"] or p.labels.get(f["id"], "")
            fields.append(f)
        visible = [f for f in fields if f["type"] not in ("checkbox", "radio") or True]
        if re.search(r"comment|kommentar", " ".join((form["action"], form["id"])), re.I):
            continue  # Kommentarformular des Blogs, keine Teilnahme
        if form["role"] == "search" or all(SEARCH.fullmatch(f["name"] or "x") for f in visible if f["type"] in ("text", "search")) and len(visible) <= 1:
            continue
        inputs = [f for f in fields if f["type"] not in ("checkbox", "radio")]
        if not inputs:
            continue
        if best is None or len(inputs) > len([x for x in best["fields"] if x["type"] not in ("checkbox", "radio")]):
            best = {**form, "fields": fields}
    embed = next((e for e in p.embeds if e), None)
    mails = [m for m in re.findall(r"mailto:([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,})", page, re.I)
             if not re.match(r"(?:datenschutz|privacy|impressum|presse|info|redaktion|support|kontakt|webmaster)@", m, re.I)]
    if best is None and embed is None and not mails:
        return None
    out = {"felder": [], "pflicht": 0, "checkboxen": [], "upload": False, "frage": None, "optionen": [], "embed": None, "embed_url": None,
           "mailto": mails[0] if mails and best is None and embed is None else None}
    if embed:
        out["embed"] = urlparse(embed).netloc
        out["embed_url"] = urljoin(base, embed) if base else embed
    if best:
        for f in best["fields"]:
            if f["type"] in ("checkbox", "radio"):
                lab = (f["label"] or p.labels.get(f["id"], "") or f["name"])[:140]
                if f["type"] == "checkbox":
                    out["checkboxen"].append({"text": lab, "pflicht": f["req"], "werbung": bool(CONSENT_NEWS.search(lab))})
                continue
            q = f["label"] or f["ph"] or f["aria"]
            is_q = bool(q) and f["type"] not in ("email", "tel", "file", "date") and (
                "?" in q or re.search(r"frage|antwort|lösung|loesung|wieviele|wie viele", " ".join((q, f["name"])), re.I))
            k = "antwort" if is_q else kind_of(f)
            if k not in out["felder"]:
                out["felder"].append(k)
            if f["req"] or (f["label"] or "").rstrip().endswith("*"):
                out["pflicht"] += 1
            if k == "datei":
                out["upload"] = True
            if is_q:
                out["frage"] = out["frage"] or re.sub(r"\s+", " ", q).strip()[:200]
                if f["options"]:
                    out["optionen"] = f["options"][:8]
            elif f["tag"] == "select" and f["options"] and re.search(r"antwort|lösung|frage", " ".join((f["label"], f["name"])), re.I):
                out["frage"] = out["frage"] or (f["label"] or "Antwort wählen")
                out["optionen"] = f["options"][:8]
        out["pflicht"] += sum(1 for c in out["checkboxen"] if c["pflicht"])
        if best.get("action") and not best["action"].startswith(("javascript:", "#")):
            out["action"] = urljoin(base, best["action"]) if base else best["action"]
        if best.get("id"):
            out["form_id"] = best["id"]
    n = len(out["felder"])
    out["aufwand"] = "hoch" if out["upload"] or out["pflicht"] > 6 or n > 8 else "mittel" if out["pflicht"] > 3 or out["frage"] or n > 4 else "gering"
    return out
