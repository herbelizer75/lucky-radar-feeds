"""F7 Veranstalter-Beobachtung: Seiten bewährter Veranstalter direkt nach neuen Gewinnspielen absuchen (nur Lesen, GET).

Bewährt = das Veranstalter-Gedächtnis (data/orgs.json) kennt mindestens 3 unauffällige und keine ausgeschlossene Aktion.
Je Lauf kommen einige Veranstalter an die Reihe (der am längsten nicht besuchte zuerst)."""
import re
from collections import Counter
from urllib.parse import urlparse

import enrich

PER_RUN = 12      # Veranstalter je Sammlerlauf
MAX_NEW = 4       # neue Aktionen je Veranstalter und Lauf
MIN_OK = 3
SOURCE = "Veranstalter-Beobachtung"
LINK_RE = r"(?i)gewinnspiel|verlos|gewinnen|adventskalender|tuerchen|türchen|mitmachen|preisausschreiben"
SKIP_PATH = re.compile(r"/(?:category|categories|tag|tags|kategorie|thema|page|seite|autor|author|feed|search|suche)/|/page/\d|\.(?:jpg|png|pdf|xml)$", re.I)
NAV_TITLE = re.compile(r"(?:gewinnspiele?|zur |zum |weiter|mehr |teilnahmebedingungen|alle |seite )", re.I)
FALLBACK_HUBS = ("/gewinnspiele/", "/gewinnspiel/")


def brand_hubs(brands):
    """Große Marken/Händler aus brands.json: {Domain: [Übersichtsseiten]} (Schlüssel mit „_“ sind Kommentare)."""
    return {d: h for d, h in brands.items() if not d.startswith("_") and isinstance(h, list) and h}


def eligible(orgs):
    """Domains mit bewährtem Verlauf (ohne Sammelseiten)."""
    return sorted(d for d, o in orgs.items() if d and o.get("ok", 0) >= MIN_OK and o.get("raus", 0) == 0
                  and not enrich.is_aggregator("https://" + d))


def pick(domains, last, n=PER_RUN):
    """Die am längsten nicht besuchten zuerst; nie besuchte vor allen anderen."""
    return sorted(domains, key=lambda d: (last.get(d) or "", d))[:n]


def hubs_for(domain, cards):
    """Wahrscheinlichste Übersichtsseite: Elternpfad früherer Aktionsseiten des Veranstalters, sonst Standardpfade."""
    parents = Counter()
    for c in cards:
        u = c.get("org_url") or ""
        if c.get("domain") == domain and u.startswith("https://"):
            p = urlparse(u)
            path = p.path.rsplit("/", 1)[0] + "/"
            if path != "/" and re.search(LINK_RE, path):
                parents[f"https://{p.netloc}{path}"] += 1
    if parents:
        return [parents.most_common(1)[0][0]] + [f"https://{domain}{p}" for p in FALLBACK_HUBS]
    return [f"https://{domain}{p}" for p in FALLBACK_HUBS]


def entries(page, base, hub, domain, parse_list_page):
    """Einträge der Übersichtsseite: Links desselben Veranstalters, die nach Gewinnspiel aussehen, ohne die Übersicht selbst."""
    out = []
    for e in parse_list_page(page, base, LINK_RE):
        link = e["link"]
        if enrich.regdomain(link) != domain or link.rstrip("/") == hub.rstrip("/") or SKIP_PATH.search(urlparse(link).path):
            continue
        if urlparse(link).path.strip("/") == "" or len(e["title"]) < 12 or NAV_TITLE.match(e["title"]):
            continue
        out.append(e)
    return out
