"""Themen-Vorfilter ohne KI: ordnet Einträge anhand von Titel/Kurztext Themen zu (topics.json).

Regeln (Wunsch des Nutzers, 2026-12-18):
- Themen haben einen Status: raus, will, egal. Nur "raus" und "will" wirken.
- Mindestens ein Raus-Treffer und kein Will-Treffer: der Eintrag wird aussortiert ("Thema: <Name>").
- Raus- und Will-Treffer zugleich: der Eintrag bleibt, Vermerk "thema_konflikt".
- Kalender / Mehrfach-Aktionen und Sammelseiten werden nie aussortiert, nur gezählt.
- mode "dry" markiert nur ("topic_drop"), mode "live" sortiert wirklich aus.
Bewusst vorsichtig: lieber ein Eintrag zu viel als ein gutes Gewinnspiel weg.
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
CONFIG = HERE / "topics.json"

# Füllwörter, die in fast jedem Titel stehen und nie ein Thema begründen ("Gewinnspiel" enthält sonst "spiel").
_NOISE = re.compile(r"gewinnspiele?|verlosung(?:en)?|verlosen|verlost|gewinnen?\b|adventskalender gewinnspiel", re.I)

SAMMEL = re.compile(
    r"^(?:highlights|rock|musical|komödie|museumsufer|licht & klang)$|alle (?:aktuellen )?(?:verlosungen|gewinnspiele|adventskalender)"
    r"|in der übersicht|die besten .* gewinnspiele|gewinnspiele verfolgen|– alle (?:aktuellen )?(?:gewinnspiele|verlosungen)", re.I)
KALENDER = re.compile(
    r"adventskalender|adventkalender|\badvent\b|türchen|kalender\b|\btäglich\b|tagespreis|tagesgewinn|wöchentlich|wochenpreis|monatlich"
    r"|\d+ preise\b|preise im |glücksrad|tagesfrage|loszauber|xmas|\d+ gewinne\b", re.I)

_cache = {}


def load(path=None):
    """Liest topics.json und übersetzt die Muster. Ergebnis wird je Pfad zwischengespeichert."""
    path = Path(path or CONFIG)
    if path in _cache:
        return _cache[path]
    raw = json.loads(path.read_text(encoding="utf-8"))
    topics = []
    for t in raw.get("topics", []):
        if t.get("on", True) is False:
            continue
        topics.append({
            "id": t["id"], "name": t["name"], "status": t["status"],
            "rx": re.compile(t["pattern"], re.I),
            "and": re.compile(t["and"], re.I) if t.get("and") else None,
            "skip": re.compile(t["skip"], re.I) if t.get("skip") else None,
        })
    cfg = {"mode": raw.get("mode", "dry"), "topics": topics}
    _cache[path] = cfg
    return cfg


def form_of(text):
    t = text.lower()
    if SAMMEL.search(t):
        return "sammel"
    if KALENDER.search(t):
        return "kalender"
    return "einzel"


def hits(text, cfg):
    """Alle zutreffenden Themen als Liste von (id, name, status)."""
    t = _NOISE.sub(" ", text.lower())
    found = []
    for tp in cfg["topics"]:
        if not tp["rx"].search(t):
            continue
        if tp["skip"] and tp["skip"].search(t):
            continue
        if tp["and"] and not tp["and"].search(t):
            continue
        found.append((tp["id"], tp["name"], tp["status"]))
    return found


def assess(text, cfg=None):
    """Bewertet einen Eintrag: {form, raus, will, drop, konflikt}. drop = Name des Auslöse-Themas oder None."""
    cfg = cfg or load()
    found = hits(text, cfg)
    raus = [n for _i, n, s in found if s == "raus"]
    will = [n for _i, n, s in found if s == "will"]
    form = form_of(text)
    drop = raus[0] if raus and not will and form == "einzel" else None
    return {"form": form, "raus": raus, "will": will, "drop": drop, "konflikt": bool(raus and will)}
