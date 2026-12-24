"""Steckbriefe -> Dashboard-Einträge (comps), ohne KI. Läuft in der Cloud-Recherche per Bash.

Schritt 1 (vorbereiten):
  python to_comps.py prepare --cards cards.json --settings settings.json --known known.json --seen seen.json \
                             --today YYYY-MM-DD --out OUT
    settings.json  Daten von config/settings (categories, regions, excludedOrgs, skipTopics, minValue; das Profil wird nicht gelesen)
    known.json     Liste bekannter comps: [{"id","url","dir","domain","title"}]
    seen.json      Liste bereits bewerteter Links (config/feedstate.seen): Kürzel (siehe kurz) oder, alt, ganze Adressen
    states.json    optional: [{"id","obs"}] – Vermerke des Nutzers je Eintrag (Konto/Social/Kassenbon), gelten für den Veranstalter
  schreibt OUT/docs/<id>.json, OUT/classify.txt (eine Zeile je Eintrag für die Orts-/Kategorie-Prüfung),
  OUT/state.json (Zwischenstand)

Schritt 2 (Ortsprüfung einarbeiten, Schreibaufträge bauen):
  python to_comps.py finish --out OUT [--classified classified.json] [--url ARTEFAKT-URL] [--versions versions.json]
    classified.json  {"<n>": {"ort": "Hamburg"|null, "ortsgebunden": true|false, "cat": "<Kategorie>", "wert": 250|null}}
                     wert = geschätzter Wert des größten Einzelpreises in Euro; unter minValue (Standard 100, 0 = aus) raus
    versions.json    optional: {"<id>": <Dokumentversion>} der comps; damit entstehen die Pflege-Aufträge
  schreibt OUT/writes_1.json … (je höchstens 50 Dokumente):
    "writes"  Format für ArtifactData batch
    "files"   dasselbe im Format für db_write_files: [{"op", "path": "comps/<id>", "file_path": <absolut, unter OUT>}]
  OUT/pflege_1.json … (nur mit --versions; je höchstens 50): "ops" für db_write, setzt abgelaufene Einträge auf active "nein",
  OUT/summary.json (Zahlen fürs Protokoll; "seen" = die fertige neue Liste für config/feedstate, "new_seen" = nur die neuen Links)

Nur Python-Standardbibliothek. Keine Netzabrufe, keine personenbezogenen Daten.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

ESTABLISHED = {"bild.de", "funke.fun", "lidl.de", "rewe.de", "edeka.de", "kaufland.de", "aldi-sued.de", "aldi-nord.de", "dm.de",
               "rossmann.de", "tchibo.de", "ikea.com", "mediamarkt.de", "saturn.de", "otto.de", "lecker.de", "brigitte.de",
               "chip.de", "computerbild.de", "autobild.de", "autozeitung.de", "focus.de", "stern.de", "spiegel.de", "zeit.de",
               "faz.net", "sueddeutsche.de", "welt.de", "marieclaire.de", "bunte.de", "gala.de", "freundin.de", "burda.de",
               "swr3.de", "swr.de", "hr3.de", "ffh.de", "ndr.de", "wdr.de", "br.de", "radiohamburg.de", "antenne.de",
               "adac.de", "bahn.de", "tui.com", "hapag-lloyd.com", "hl-cruises.de", "coca-cola.de", "krombacher.de",
               "ferrero.de", "haribo.com", "milka.de", "lindt.de", "nivea.de", "douglas.de", "samsung.com", "bosch.de",
               "philips.de", "volkswagen.de", "outdoor-magazin.com", "kino.de", "deutschlandfunk.de", "radiodrei.de"}


TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|yclid|_hsenc|_hsmi|ref|ref_src|campaign|cmpid|wt_mc|"
                      r"ns_.*|piwik_.*|pk_.*|at_.*|adobe_mc)$", re.I)


def clean_url(url):
    """Entfernt Tracking-Parameter aus der Adresse (gleich wie formscan.clean_url; to_comps.py läuft allein in der Cloud)."""
    from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
    p = urlparse(url)
    return urlunparse(p._replace(query=urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])))


MIN_VALUE = 100  # Euro; Einstellung minValue überschreibt, 0 = keine Wertgrenze


def euro(x):
    """Schätzwert des Hilfsagenten: nur eine positive Zahl zählt, alles andere heißt unbekannt."""
    return round(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 else None


SEEN_LIMIT = 10000  # Notbremse: 10.000 Kürzel sind rund 150 KB, ein Datenbank-Dokument darf 256 KB groß sein


def kurz(link):
    """12-stelliges Kürzel einer Adresse; ein schon gekürzter Eintrag bleibt, wie er ist."""
    return link if re.fullmatch(r"[0-9a-f]{12}", link) else hashlib.sha1(link.encode("utf-8")).hexdigest()[:12]


def merge_seen(kept, new, limit=SEEN_LIMIT):
    """Bisherige + neue Kürzel ohne Doppelte, die ältesten fallen bei Überlänge weg."""
    return list(dict.fromkeys([*kept, *new]))[-limit:]


def form_summary(card):
    """Kurzfassung des gelesenen Formulars für das Dashboard (nur Lesen, nichts ausgefüllt)."""
    f = card.get("formular")
    if not f:
        return None
    return {"felder": f.get("felder", [])[:12], "pflicht": f.get("pflicht", 0), "aufwand": f.get("aufwand"), "upload": bool(f.get("upload")),
            "frage": f.get("frage"), "optionen": (f.get("optionen") or [])[:8], "embed": f.get("embed"),
            "embedUrl": f.get("embed_url") if (f.get("embed_url") or "").startswith("https://") else None, "mailto": f.get("mailto"),
            "werbung": sum(1 for c in f.get("checkboxen", []) if c.get("werbung")), "haken": len(f.get("checkboxen", []))}


def slug(text, n=60):
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:n].strip("-")


def doc_id(card):
    if card.get("org_url") and card.get("domain"):
        path = re.sub(r"^https?://[^/]+", "", card["org_url"]).split("?")[0].split("#")[0]
        s = card["domain"] + "--" + (slug(path, 100) or slug(card["title"]))
    else:
        s = "verz--" + slug(card["title"], 100)
    s = re.sub(r"[^a-z0-9._-]", "-", s.lower())
    return s[:120].strip("-")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode())


def domain_matches(card):
    org, dom = norm(card.get("org")), norm((card.get("domain") or "").split(".")[0])
    return bool(org and dom and (dom in org or org[:6] in dom))


def account_worth(card, worth):
    """Nur „Konto nötig“ ist der Ausschlussgrund und der Gewinn ist groß genug (Einstellung accountWorth, 0 = nie)."""
    return bool(worth) and card.get("why") == ["Konto nötig"] and (card.get("value") or 0) >= worth


def topic_hit(card, topics):
    """Thema ohne Interesse (vom Nutzer gepflegt). Veranstalter/Domain mit dem Begriff: immer raus.
    Sonst nur, wenn ALLE genannten Gewinne zum Thema gehören; gibt es mehrere Gewinne („u. a.“, Aufzählung),
    bleibt die Aktion erhalten."""
    topics = [t for t in topics if len(norm(t)) > 2]
    if not topics:
        return None
    find = lambda txt: next((t for t in topics if norm(t) in norm(txt)), None)  # noqa: E731
    hit = find(f"{card.get('org') or ''} {card.get('domain') or ''}")
    if hit:
        return hit
    txt = (card.get("prize") or "").strip() or (card.get("title") or "")
    if re.search(r"\bu\.\s?a\.|\bund (?:mehr|weitere|viele)|\bweitere|\bsowie\b|\bdiverse|\bviele\b", txt, re.I):
        return None
    parts = [x for x in re.split(r"\s*(?:,|;|\+|&|\bund\b|\bsowie\b|\boder\b|\bplus\b)\s*", txt, flags=re.I) if len(x) > 2]
    hits = [find(x) for x in parts]
    return hits[0] if parts and all(hits) else None


def is_excluded(card, excl):
    """Gesperrter Veranstalter: Eintrag passt auf die Domain (auch Unterdomain) oder, ohne Punkt geschrieben
    („funke“), auf den Veranstalternamen bzw. den Namen der Domain."""
    dom = (card.get("domain") or "").lower()
    names = {norm(card.get("org")), norm(dom.split(".")[0])} - {""}
    for e in excl:
        e = (e or "").strip().lower()
        if not e:
            continue
        if "." in e:
            if dom == e or dom.endswith("." + e):
                return True
        elif any(norm(e) in n for n in names):
            return True
    return False


OBS_REASONS = {"app": ("Nur in der App", 1), "lokal": ("Nur lokal/regional", 1), "aufwand": ("Aufwand zu groß", 1), "kunde": ("Nur für Kunden", 1), "login": ("Konto nötig", 1), "social": ("nur Social Media", 2), "receipt": ("Kassenbon nötig", 2)}


def observed_blocks(known, states):
    """Rückmeldung des Nutzers: Vermerke aus den Dashboard-Karten („Konto nötig“, „nur Social Media“, „Kassenbon nötig“)
    gelten für den Veranstalter. Ein Konto ist Sache des Veranstalters und gilt ab 1 Vermerk für alle seine Aktionen;
    Social Media und Kassenbon sind oft nur eine einzelne Aktion und zählen erst ab 2 verschiedenen Aktionen.
    Rückgabe: {domain: Begründung}."""
    dom_of = {k.get("id"): k.get("domain") for k in known if k.get("id") and k.get("domain")}
    seen = {}
    for st in states or []:
        dom = dom_of.get(st.get("id"))
        if not dom:
            continue
        for kind, on in (st.get("obs") or {}).items():
            if on and kind in OBS_REASONS:
                seen.setdefault(dom, {}).setdefault(kind, set()).add(st["id"])
    out = {}
    for dom, kinds in seen.items():
        for kind, (label, need) in OBS_REASONS.items():  # Reihenfolge: Konto vor Social vor Kassenbon
            if len(kinds.get(kind, ())) >= need:
                out[dom] = f"{label} (von dir beobachtet)"
                break
    return out


def region_of(card, regions):
    text = " ".join(str(card.get(k) or "") for k in ("title", "summary", "org", "page_title", "org_url"))
    for r in regions:
        key = r.split(" ")[0]  # "Frankfurt am Main" -> "Frankfurt"
        if re.search(rf"\b{re.escape(key)}", text, re.I):
            return r
    return None


def build_doc(card, today, cats, regions, mem):
    pre = card["verdict"]  # ok | unklar
    st_terms = card.get("checks", {}).get("terms")
    verif = "voll" if card.get("org_url") and st_terms else "teilweise" if card.get("org_url") else "verzeichnis"
    established = card.get("domain") in ESTABLISHED or bool(mem and mem.get("ok", 0) >= 3 and mem.get("raus", 0) == 0)
    cat = card.get("cat") if card.get("cat") in cats else "Sonstiges"
    hints = card.get("why", []) + card.get("warn", [])
    org = card.get("org") or card.get("domain") or "unbekannt"
    dl = card.get("deadline")
    prize = (card.get("prize") or card["title"])[:200]
    if pre == "ok":
        pitch = f"{prize} bei {org}" + (f", Teilnahme bis {dl[8:10]}.{dl[5:7]}.{dl[:4]}" if dl else "") + "."
    else:
        pitch = "Automatisch vorgeprüft, bitte selbst prüfen: " + "; ".join(hints) + "."
    url = clean_url(card["org_url"]) if (card.get("org_url") or "").startswith("https://") else None
    news = {"ja": "veranstalter", "nein": "nein"}.get(card.get("news"), "unbekannt")
    return {
        "title": card["title"][:200], "org": org, "domain": card.get("domain"), "url": url,
        "terms": card.get("terms_url") if (card.get("terms_url") or "").startswith("https://") else None,
        "dir": card["link"], "sources": card.get("read", [])[:6],
        "prize": prize, "cat": cat, "count": card.get("count"), "value": card.get("value"),
        "valueBasis": "geschätzt" if card.get("value") else "unbekannt",
        "start": None, "deadline": dl, "active": "ja" if dl and dl >= today else "unbekannt",
        "elig": "Teilnahme aus Deutschland belegt." if card.get("de") == "ja" else "Teilnahmeberechtigung nicht automatisch belegt.",
        "eligDE": card.get("de", "unbekannt"), "minAge": card.get("minAge"),
        "freq": card.get("freq") or "unbekannt", "freqNote": card.get("freq_satz") or card.get("mehrfach"),
        "method": card.get("method") or "sonstiges", "fields": [], "login": False,
        "captcha": card.get("captcha", "unbekannt"), "social": False, "receiptPart": False,
        "news": news, "newsNote": "Werbeeinwilligung evtl. Pflicht" if news == "veranstalter" else None,
        "purchase": "nein" if card.get("kauf") == "nein" else "unbekannt",
        "flags": {"third_party_marketing_consent": True} if "Datenweitergabe an Dritte zu Werbezwecken" in hints else {},
        "auto": "unklar", "autoNote": None, "a": None, "aConf": "keine_frage",
        "ev": {"official_terms_found": bool(st_terms), "imprint_found": bool(card.get("checks", {}).get("imprint")),
               "privacy_policy_found": bool(card.get("checks", {}).get("privacy")), "organizer_identified": bool(card.get("org")),
               "domain_matches_organizer": domain_matches(card), "established_organization": established,
               "https": bool(card.get("checks", {}).get("https")), "excessive_data_collection": False, "unclear_sponsors": False,
               "fake_urgency_or_too_good": False, "lookalike_domain": False},
        "intensity": "unbekannt", "intensityWhy": None,
        "verif": verif, "verifiedAt": today,
        "facts": {"deadline": "verifiziert" if dl else "unbekannt", "value": "geschätzt" if card.get("value") else "unbekannt",
                  "eligibility": "verifiziert" if card.get("de") == "ja" else "unbekannt", "frequency": "verifiziert" if card.get("freq") in ("täglich", "wöchentlich", "einmalig") else "unbekannt",
                  "newsletter": "verifiziert" if card.get("news") in ("ja", "nein") else "unbekannt", "answer": "unbekannt"},
        "about": card.get("about"), "ortHint": card.get("ort"),
        "regional": region_of(card, regions), "lokal": bool(card.get("lokal")), "linkNote": card.get("link_hinweis"), "pitch": pitch[:300], "found": today,
        "form": form_summary(card), "formRead": bool(card.get("form_read")), "q": (card.get("formular") or {}).get("frage"),
        "pre": pre, "preHints": hints[:6], "belege": card.get("belege", [])[:5], "source": card.get("source"),
    }


SUPPORTED_SCHEMA = 1  # höchste Version von cards.json, die dieses Skript versteht (fehlt das Feld, gilt Version 1)


def read_cards(path):
    """Liest cards.json und bricht bei einer neueren Version ab, statt falsch umzuwandeln."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    version = data.get("schema", 1)
    if version > SUPPORTED_SCHEMA:
        print(json.dumps({"fehler": "schema", "cards_schema": version, "unterstuetzt": SUPPORTED_SCHEMA,
                          "hinweis": "to_comps.py ist älter als der Sammler: Skript im Repository aktualisieren, nichts eingetragen"},
                         ensure_ascii=False))
        sys.exit(2)
    return data["cards"], version


def prepare(a):
    cards, schema = read_cards(a.cards)
    st = json.loads(Path(a.settings).read_text(encoding="utf-8"))
    st = st.get("data", st)
    known = json.loads(Path(a.known).read_text(encoding="utf-8")) if a.known else []
    old_seen = [kurz(x) for x in json.loads(Path(a.seen).read_text(encoding="utf-8"))] if a.seen else []
    seen = set(old_seen)
    # Nur merken, was der Sammler noch liefert. Liefert er gar nichts, bleibt alles erhalten.
    alive = {kurz(x) for c in cards for x in (c["link"], *c.get("also", []))}
    kept = [x for x in old_seen if x in alive or not cards]
    cats = {c["name"]: c for c in st.get("categories", [])}
    regions = st.get("regions", [])
    excl = set(st.get("excludedOrgs", []))
    topics = [x for x in st.get("skipTopics", []) if isinstance(x, str)]
    worth = int(st.get("accountWorth", 1000) or 0)
    min_value = int(st.get("minValue", MIN_VALUE) or 0)
    states = json.loads(Path(a.states).read_text(encoding="utf-8")) if a.states else []
    observed = observed_blocks(known, states)
    pre_of = {k.get("id"): k.get("pre") for k in known}
    flagged = [x for x in states if any((x.get("obs") or {}).get(k) for k in OBS_REASONS)]
    k_ids = {k.get("id") for k in known}
    k_urls = {u for k in known for u in (k.get("url"), k.get("dir")) if u}
    k_titles = {norm(k.get("title"))[:40] for k in known if k.get("title")}
    orgs = {}
    expired = [k["id"] for k in known if k.get("id") and k.get("deadline") and k["deadline"] < a.today and k.get("active") != "nein"]
    out = Path(a.out)
    (out / "docs").mkdir(parents=True, exist_ok=True)
    count = {"schema": schema, "karten": len(cards), "offen": 0, "schon_bekannt": 0, "raus": {}, "eingetragen_ok": 0, "eingetragen_selbst_pruefen": 0,
             "rueckmeldung": {"vermerke": len(flagged), "bei_urteil_ok": sum(1 for x in flagged if pre_of.get(x.get("id")) == "ok"),
                              "veranstalter_gesperrt": len(observed)}}
    new_seen, rows, ids = [], [], set()

    def drop(card, why):
        count["raus"][why] = count["raus"].get(why, 0) + 1
        new_seen.append(card["link"])
        new_seen.extend(card.get("also", []))

    for c in cards:
        if kurz(c["link"]) in seen:
            continue
        if c["verdict"] == "offen":
            count["offen"] += 1
            continue
        if c["verdict"] == "raus":
            if account_worth(c, worth):  # Doppelregel: lohnender Gewinn hebt „Konto nötig“ auf, Nutzer prüft selbst
                c = {**c, "verdict": "unklar", "why": [f"Konto nötig – Gewinn ab {worth:,} € lohnt evtl. ein Konto".replace(",", ".")]}
            else:
                drop(c, ", ".join(c.get("why", [])) or "raus")
                continue
        if c.get("deadline") and c["deadline"] < a.today:
            drop(c, "abgelaufen")
            continue
        if is_excluded(c, excl):
            drop(c, "Veranstalter ausgeschlossen")
            continue
        if c.get("lokal") and not region_of(c, regions):
            drop(c, "Lokal/regional außerhalb deiner Region")
            continue
        hit = topic_hit(c, topics)
        if hit:
            drop(c, "Kein Interesse am Thema")
            continue
        if c.get("domain") in observed:
            drop(c, observed[c["domain"]])
            continue
        if cats.get(c.get("cat"), {}).get("off"):
            drop(c, "Kategorie ausgeschlossen")
            continue
        i = doc_id(c)
        if i in k_ids or i in ids or (c.get("org_url") in k_urls) or c["link"] in k_urls or norm(c["title"])[:40] in k_titles:
            count["schon_bekannt"] += 1
            new_seen.append(c["link"])
            continue
        doc = build_doc(c, a.today, cats, regions, c.get("org_memory"))
        ids.add(i)
        (out / "docs" / f"{i}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        n = len(rows) + 1
        rows.append({"n": n, "id": i, "link": c["link"], "also": c.get("also", []), "pre": c["verdict"]})
        hint = " ".join(x for x in [(c.get("about") or "")[:90], f"[Ort: {c['ort']}]" if c.get("ort") else "",
                                 f"[Gewinn: {doc['prize'][:90]}]" if doc["prize"] != c["title"][:200] else ""] if x)
        orgs[n] = f"{n} | {c['title'][:110]}{(' – ' + hint) if hint else ''} | {(c.get('org') or c.get('domain') or '-')[:40]} | {doc['cat']}"
    (out / "classify.txt").write_text("\n".join(orgs.values()) + "\n", encoding="utf-8")
    (out / "state.json").write_text(json.dumps({"rows": rows, "count": count, "new_seen": new_seen, "regions": regions,
                                                "cats": list(cats), "expired": expired, "kept": kept, "min_value": min_value}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"zu_klaeren": len(rows), **count}, ensure_ascii=False))


def finish(a):
    out = Path(a.out)
    state = json.loads((out / "state.json").read_text(encoding="utf-8"))
    cls = json.loads(Path(a.classified).read_text(encoding="utf-8")) if a.classified else {}
    regions, cats, count, new_seen = state["regions"], set(state["cats"]), state["count"], state["new_seen"]
    keys = [r.split(" ")[0].lower() for r in regions]
    writes = []
    for r in state["rows"]:
        p = out / "docs" / f"{r['id']}.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        k = cls.get(str(r["n"])) or {}
        ort = (k.get("ort") or "").strip()
        local = ort and any(key in ort.lower() for key in keys)
        if k.get("ortsgebunden") and ort and not local:
            count["raus"]["ortsgebunden außerhalb der Region"] = count["raus"].get("ortsgebunden außerhalb der Region", 0) + 1
            new_seen.append(r["link"])
            new_seen.extend(r["also"])
            continue
        est, min_value = euro(k.get("wert")), state.get("min_value", MIN_VALUE)
        top = max((x for x in (doc.get("value"), est) if x), default=None)  # im Zweifel zählt der höhere Wert
        if min_value and top is not None and top < min_value:
            why = f"Wert unter {min_value} €"
            count["raus"][why] = count["raus"].get(why, 0) + 1
            new_seen.append(r["link"])
            new_seen.extend(r["also"])
            continue
        if est and not doc.get("value"):
            doc["value"], doc["valueBasis"], doc["facts"]["value"] = est, "geschätzt", "geschätzt"
        if local and not doc.get("regional"):
            doc["regional"] = next(rg for rg in regions if rg.split(" ")[0].lower() in ort.lower())
        if k.get("cat") in cats:
            doc["cat"] = k["cat"]
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        writes.append({"collection": "comps", "doc_id": r["id"], "file_path": os.path.abspath(p), "op": "set"})
        count["eingetragen_ok" if r["pre"] == "ok" else "eingetragen_selbst_pruefen"] += 1
        new_seen.append(r["link"])
        new_seen.extend(r["also"])
    files = []
    for i in range(0, len(writes), 50):
        f = out / f"writes_{i // 50 + 1}.json"
        chunk = writes[i:i + 50]
        body = {"action": "batch", "writes": chunk,
                "files": [{"op": w["op"], "path": f"{w['collection']}/{w['doc_id']}", "file_path": w["file_path"]} for w in chunk]}
        if a.url:
            body["url"] = a.url
        f.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        files.append(os.path.abspath(f))
    summary = {"count": count, "write_files": files, "ids": [w["doc_id"] for w in writes], "new_seen": list(dict.fromkeys(new_seen)),
               "seen": merge_seen(state.get("kept", []), [kurz(x) for x in new_seen])}
    report = {"count": count, "write_files": files}
    if a.versions:
        summary["pflege_files"] = report["pflege_files"] = maintenance(out, state.get("expired", []), a.versions, count)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


def maintenance(out, expired, versions_path, count):
    """Abgelaufene Einträge auf active "nein" setzen (Format db_write). Ohne bekannte Version wird nichts geschrieben,
    weil db_write für vorhandene Dokumente ifVersion verlangt."""
    versions = json.loads(Path(versions_path).read_text(encoding="utf-8"))
    ops = [{"op": "merge", "path": f"comps/{i}", "data": {"active": "nein"}, "ifVersion": versions[i]} for i in expired if versions.get(i)]
    count["pflege"] = {"inaktiv": len(ops), "ohne_version": len(expired) - len(ops)}
    files = []
    for n in range(0, len(ops), 50):
        f = out / f"pflege_{n // 50 + 1}.json"
        f.write_text(json.dumps({"ops": ops[n:n + 50]}, ensure_ascii=False), encoding="utf-8")
        files.append(os.path.abspath(f))
    return files


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p1 = sp.add_parser("prepare")
    for k in ("cards", "settings", "out", "today"):
        p1.add_argument("--" + k, required=True)
    p1.add_argument("--known")
    p1.add_argument("--seen")
    p1.add_argument("--states")
    p2 = sp.add_parser("finish")
    p2.add_argument("--out", required=True)
    p2.add_argument("--classified")
    p2.add_argument("--url")
    p2.add_argument("--versions")
    a = ap.parse_args()
    prepare(a) if a.cmd == "prepare" else finish(a)
