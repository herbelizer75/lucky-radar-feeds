"""Lucky Radar Feed-Sammler.

Holt alle paar Stunden die Gewinnspiel-Feeds aus sources.json, merkt sich neue
Einträge und schreibt sie nach data/. Keine KI, keine personenbezogenen Daten,
nur Python-Standardbibliothek.

Ausgabe:
  data/items.json        alle Einträge der letzten KEEP_DAYS Tage, je mit deadline, excluded
                         (Grund des Vorfilters oder null), dup_of, also, flags
  data/candidates.json   nur die Einträge, die den Vorfilter bestehen (ohne Dubletten)
  data/status.json       Zustand je Quelle (ok/Fehler, Anzahl, letzter Erfolg)
  data/pages/N.txt       die Kandidaten als kompakte Textseiten (<= PAGE_BYTES),
                         neueste zuerst – für Leser, die nur kleine Seiten verkraften
  data/details.json      Zwischenspeicher der Vorprüfung (enrich.py) je Link
  data/cards.json        Steckbriefe aller Kandidaten mit Urteil ok/unklar/raus/offen
  data/orgs.json         Gedächtnis je Veranstalter-Domain (wie oft gesehen, ok, raus)
"""
import email.utils
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import enrich  # noqa: E402
import prefilter  # noqa: E402
import watch  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
KEEP_DAYS = 21
ENRICH_BUDGET = 300      # höchstens so viele neue Vorprüfungen je Lauf
ENRICH_SECONDS = 14 * 60  # Zeitgrenze der Vorprüfung je Lauf
BACKFILL_BUDGET = 80     # so viele ältere Einträge je Lauf um Formular und Rhythmus ergänzen
BACKFILL_SECONDS = 4 * 60
SUMMARY_CHARS = 220
PAGE_BYTES = 24000
TIMEOUT = 30
UA = "LuckyRadar-Feedsammler/1.0 (+RSS-Reader, alle 3 Stunden)"

ATOM = "{http://www.w3.org/2005/Atom}"


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clean(text, limit=None):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return iso(dt)


def fetch(url):
    # Manche Server (z. B. gewinnguide) antworten zeitweise mit 415/406, wenn der Accept-Header zu speziell ist:
    # dann einmal mit allgemeinem Accept wiederholen.
    last = None
    for accept in ("application/rss+xml, application/atom+xml, application/xml, text/xml, */*", "*/*"):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in (406, 415):
                raise
    raise last


def parse_feed(raw):
    root = ET.fromstring(raw)
    out = []
    for it in root.iter("item"):
        out.append({
            "title": clean(it.findtext("title")),
            "link": (it.findtext("link") or "").strip(),
            "published": parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")),
            "summary": clean(it.findtext("description") or it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"), SUMMARY_CHARS),
        })
    for it in root.iter(ATOM + "entry"):
        link = ""
        for l in it.findall(ATOM + "link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href", "")
                break
        out.append({
            "title": clean(it.findtext(ATOM + "title")),
            "link": link.strip(),
            "published": parse_date(it.findtext(ATOM + "published") or it.findtext(ATOM + "updated")),
            "summary": clean(it.findtext(ATOM + "summary") or it.findtext(ATOM + "content"), SUMMARY_CHARS),
        })
    return [x for x in out if x["link"].startswith("http") and x["title"]]


def parse_list_page(page, base, link_re, require_text=None):
    """Einträge aus einer Listenseite (HTML): Links, die auf link_re passen. Der Titel kommt aus dem Link-Text:
    bevorzugt „★ Titel bis 31.12. · Veranstalter“ (gewinnspielchecker), sonst der längste Link-Text. Mit require_text
    zählen nur Links, zu denen es auf der Seite auch einen Link mit diesem Text gibt (z. B. „weiterlesen“)."""
    rx = re.compile(link_re)
    texts = {}
    for href, txt in enrich.links_of(page, base):
        href = href.split("#")[0].split("?")[0]
        if rx.search(href):
            texts.setdefault(href, []).append(txt)
    out = []
    for href, ts in texts.items():
        if require_text and not any(require_text in t.lower() for t in ts):
            continue
        star = next((t for t in ts if t.startswith("★")), None)
        title, summary = "", ""
        if star:
            body = star.lstrip("★ ").strip()
            body, _, org = body.partition(" · ")
            m = re.search(r"\s+bis (\d{1,2}\.\d{1,2}\.)\s*$", body)
            if m:
                body, summary = body[: m.start()], f"Teilnahme bis {m.group(1)}"
            title = body
            summary = " ".join(x for x in (f"Von {org}." if org else "", summary) if x)
        else:
            cand = [t for t in ts if len(t) >= 12 and "weiterlesen" not in t.lower() and not t.lower().startswith("zum angebot")]
            title = max(cand, key=len) if cand else ""
        title = clean(title)
        if title:
            out.append({"title": title, "link": href, "published": None, "summary": clean(summary, SUMMARY_CHARS)})
    return out


def fetch_list(src):
    """Alle Seiten einer Listenquelle holen. src: pages (feste URLs) oder page_url mit {n} und pages_n; link_re; require_text."""
    urls = list(src.get("pages") or [])
    if src.get("page_url"):
        urls += [src["page_url"].format(n=n) for n in range(1, int(src.get("pages_n", 3)) + 1)]
    entries, errors, seen = [], [], set()
    for u in urls:
        final, page = enrich.get(u)
        if not final:
            errors.append(f"{u}: {page}")
            continue
        for e in parse_list_page(page, final, src["link_re"], src.get("require_text")):
            if e["link"] not in seen:
                seen.add(e["link"])
                entries.append(e)
    if not entries and errors:
        raise RuntimeError("; ".join(errors)[:160])
    return entries


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_pages(items):
    pages_dir = DATA / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    for old in pages_dir.glob("*.txt"):
        old.unlink()
    header = "erstmals gesehen (UTC) | Quelle | Frist | Hinweise | Titel | Link | Kurztext\n"
    pages, cur = [], header
    for it in items:
        hints = ",".join(it.get("flags", []) + ([f"auch bei {len(it['also'])} weiteren"] if it.get("also") else []))
        line = " | ".join([it["first_seen"], it["source"], it.get("deadline") or "-", hints or "-",
                           it["title"], it["link"], it["summary"]]) + "\n"
        if len((cur + line).encode("utf-8")) > PAGE_BYTES and cur != header:
            pages.append(cur)
            cur = header
        cur += line
    pages.append(cur)
    for n, text in enumerate(pages, 1):
        (pages_dir / f"{n}.txt").write_text(text, encoding="utf-8")
    return len(pages)


def main():
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    DATA.mkdir(exist_ok=True)
    store = load_json(DATA / "items.json", {"items": []})
    status = load_json(DATA / "status.json", {"sources": {}})
    known = {it["link"]: it for it in store.get("items", [])}
    started = now_utc()
    stamp = iso(started)
    new_total = 0

    for src in sources:
        if not src.get("on", True):
            continue
        name, url = src["name"], src.get("url") or (src.get("pages") or [src.get("page_url", "")])[0]
        st = status["sources"].setdefault(name, {"url": url})
        st["url"] = url
        try:
            entries = fetch_list(src) if src.get("type") == "list" else parse_feed(fetch(url))
            new = 0
            for e in entries:
                if e["link"] in known:
                    continue
                if src.get("max_new") and new >= src["max_new"]:
                    break  # Listenquellen laufen gestaffelt ein: der Rest kommt im nächsten Lauf
                e["source"] = name
                e["first_seen"] = stamp
                known[e["link"]] = e
                new += 1
            st.update(ok=True, error=None, last_ok=stamp, in_feed=len(entries), new_last_run=new)
            new_total += new
            print(f"{name}: {len(entries)} im Feed, {new} neu")
        except Exception as exc:  # eine kaputte Quelle darf den Lauf nicht stoppen
            st.update(ok=False, error=f"{type(exc).__name__}: {str(exc)[:160]}", new_last_run=0)
            st["fails"] = st.get("fails", 0) + 1
            print(f"{name}: FEHLER {st['error']}", file=sys.stderr)
        if st.get("ok"):
            st["fails"] = 0

    try:
        new_total += watch_run(known, stamp, status)
    except Exception as exc:  # die Beobachtung darf den Lauf nie stoppen
        print(f"{watch.SOURCE}: FEHLER {type(exc).__name__}: {str(exc)[:120]}", file=sys.stderr)

    cutoff = iso(started - timedelta(days=KEEP_DAYS))
    items = sorted((it for it in known.values() if it["first_seen"] >= cutoff),
                   key=lambda it: (it["first_seen"], it.get("published") or ""), reverse=True)
    stats = prefilter.apply(items, started.date())
    cands = [it for it in items if not it["excluded"] and not it["dup_of"]]
    n_pages = write_pages(cands)

    # Vorprüfung ohne KI: Detailseiten, Veranstalterseite, Teilnahmebedingungen
    today = started.date()
    cache = load_json(DATA / "details.json", {})
    links = {it["link"] for it in items}
    cache = {k: v for k, v in cache.items() if k in links}
    live = [c for c in cands if not c.get("deadline") or c["deadline"] >= today.isoformat()]
    done, todo = enrich.run(live, cache, today, ENRICH_BUDGET, started.timestamp() + ENRICH_SECONDS)
    bf_done, bf_left = enrich.backfill(cache, BACKFILL_BUDGET, time.time() + BACKFILL_SECONDS)
    orgs = build_orgs(cands, cache, today)
    cards = []
    for c in cands:
        if c["link"] in cache:
            cd = enrich.card(c, cache[c["link"]], today)
            o = orgs.get(cd["domain"] or "")
            cd["org_memory"] = {"gesehen": o["seen"], "ok": o["ok"], "raus": o["raus"]} if o else None
            enrich.apply_org_memory(cd, o)
        else:
            cd = {"link": c["link"], "source": c["source"], "first_seen": c["first_seen"], "title": c["title"],
                  "summary": c.get("summary", "")[:220], "deadline": c.get("deadline"), "flags": c.get("flags", []),
                  "also": [a["link"] for a in c.get("also", [])], "verdict": "offen", "why": ["noch nicht vorgeprüft"]}
        cards.append(cd)
    vstats = {}
    for cd in cards:
        vstats[cd["verdict"]] = vstats.get(cd["verdict"], 0) + 1
    status["enrich"] = {"neu_geprueft": done, "geplant": todo, "urteile": vstats, "nachgetragen": bf_done, "nachzutragen": bf_left}
    source_report(status, cards)
    (DATA / "details.json").write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
    (DATA / "orgs.json").write_text(json.dumps({"updated": stamp, "orgs": orgs}, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "cards.json").write_text(json.dumps({"schema": enrich.SCHEMA, "updated": stamp, "count": len(cards), "urteile": vstats, "cards": cards},
                                                ensure_ascii=False, indent=0), encoding="utf-8")
    store = {"updated": stamp, "keep_days": KEEP_DAYS, "count": len(items), "pages": n_pages, "items": items}
    status["updated"] = stamp
    status["schema"] = enrich.SCHEMA
    status["prefilter"] = stats
    (DATA / "candidates.json").write_text(json.dumps({"updated": stamp, "count": len(cands), "items": cands}, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "items.json").write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"gesamt {len(items)} Einträge, {new_total} neu; Vorfilter: {stats['kept']} Kandidaten, "
          f"{stats['duplicates']} Dubletten, aussortiert {stats['excluded']}; {n_pages} Textseiten; "
          f"Vorprüfung: {done} neu geprüft, Urteile {vstats}")


ALERT_FAILS = 3  # so viele Fehlläufe in Folge, bis eine Quelle als Warnung erscheint


def source_report(status, cards):
    """Ergiebigkeit je Quelle (Urteile der aktuellen Kandidaten) und Warnliste für kaputte Quellen."""
    per = {}
    for cd in cards:
        u = per.setdefault(cd["source"], {})
        u[cd["verdict"]] = u.get(cd["verdict"], 0) + 1
    alerts = []
    for name, st in status["sources"].items():
        u = per.get(name, {})
        st["urteile"] = u
        total = sum(u.values())
        st["ok_anteil"] = round(u.get("ok", 0) / total, 2) if total else None
        if st.get("fails", 0) >= ALERT_FAILS:
            alerts.append(f"{name}: {st['fails']} Fehlläufe in Folge ({st.get('error')})")
        elif st.get("ok") and total == 0 and st.get("in_feed", 0) > 0:
            alerts.append(f"{name}: liefert Einträge, aber keiner besteht den Vorfilter")
    status["alerts"] = alerts


def watch_run(known, stamp, status):
    """F7: Übersichtsseiten bewährter Veranstalter absuchen; neue Aktionen laufen wie Feed-Einträge durch Vorfilter und Vorprüfung."""
    orgs = load_json(DATA / "orgs.json", {}).get("orgs", {})
    cards = load_json(DATA / "cards.json", {}).get("cards", [])
    state = load_json(DATA / "watch.json", {"last": {}})
    last = state.setdefault("last", {})
    brands = watch.brand_hubs(load_json(ROOT / "brands.json", {}))
    todo = [d for d in watch.pick(watch.eligible(orgs), last) if d not in brands] + sorted(brands)
    st = status["sources"].setdefault(watch.SOURCE, {"url": "Übersichtsseiten bewährter Veranstalter"})
    new, in_feed, fails = 0, 0, 0
    for dom in todo:
        last[dom] = stamp
        got, ok = [], False
        for hub in (brands.get(dom) or watch.hubs_for(dom, cards)):
            final, page = enrich.get(hub)
            if not final:
                continue
            ok = True
            got = watch.entries(page, final, hub, dom, parse_list_page)
            if got:
                break
        fails += 0 if ok else 1
        in_feed += len(got)
        added = 0
        for e in got:
            if e["link"] in known or added >= watch.MAX_NEW:
                continue
            e.update(source=watch.SOURCE, first_seen=stamp)
            known[e["link"]] = e
            added += 1
        new += added
    st.update(ok=True, error=None, last_ok=stamp, in_feed=in_feed, new_last_run=new, fails=0, besucht=len(todo), ohne_antwort=fails)
    state["last"] = {d: t for d, t in last.items() if d in orgs}
    (DATA / "watch.json").write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{watch.SOURCE}: {len(todo)} Veranstalter, {in_feed} Einträge, {new} neu")
    return new


def build_orgs(cands, cache, today):
    """Gedächtnis je Veranstalter-Domain aus allen vorgeprüften Kandidaten der letzten Wochen."""
    orgs = {}
    for c in cands:
        d = cache.get(c["link"])
        if not d or not d.get("org_url"):
            continue
        cd = enrich.card(c, d, today)
        dom = cd["domain"]
        o = orgs.setdefault(dom, {"name": cd["org"], "seen": 0, "ok": 0, "raus": 0, "gruende": {}, "terms": 0, "imprint": 0})
        o["seen"] += 1
        o["name"] = o["name"] or cd["org"]
        o["terms"] += bool(cd["checks"]["terms"])
        o["imprint"] += bool(cd["checks"]["imprint"])
        if cd["verdict"] == "ok" and not cd.get("schwach"):  # nur eindeutig belegte „ok“ machen einen Veranstalter „etabliert“
            o["ok"] += 1
        elif cd["verdict"] == "raus":
            o["raus"] += 1
            for w in cd["why"]:
                o["gruende"][w] = o["gruende"].get(w, 0) + 1
    return orgs


if __name__ == "__main__":
    main()
