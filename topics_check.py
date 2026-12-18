"""Probelauf der Themen-Regeln gegen den Bestand (data/cards.json), ohne etwas zu ändern.

  python topics_check.py            Zusammenfassung je Thema: wie viele Karten würden aussortiert, Beispiele
  python topics_check.py thema ID   alle Treffer eines Themas (Auslöser oder Konflikt)
  python topics_check.py konflikt   Karten mit Raus- und Will-Treffer
Gezählt werden nur Karten, die nicht schon "raus" sind.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import topics

DATA = Path(__file__).parent / "data"


def text_of(c):
    return f"{c['title']} {c.get('prize') or ''}"


def run():
    cfg = topics.load()
    cards = json.loads((DATA / "cards.json").read_text(encoding="utf-8"))["cards"]
    rows = []
    for c in cards:
        if c["verdict"] == "raus":
            continue
        rows.append((c, topics.assess(text_of(c), cfg)))
    return cfg, rows


def main(argv):
    cfg, rows = run()
    drop = defaultdict(list)
    for c, a in rows:
        if a["drop"]:
            drop[a["drop"]].append(c)
    if argv[:1] == ["konflikt"]:
        for c, a in rows:
            if a["konflikt"]:
                print(f"{(c.get('prize') or c['title'])[:60]} | raus: {', '.join(a['raus'])} | will: {', '.join(a['will'])}")
        return
    if argv[:1] == ["thema"] and len(argv) > 1:
        name = next((t["name"] for t in cfg["topics"] if t["id"] == argv[1]), None)
        for c, a in rows:
            if name in a["raus"]:
                print(f"{'DROP' if a['drop'] == name else a['form'][:7]:8} {(c.get('prize') or c['title'])[:70]} | will: {', '.join(a['will'])}")
        return
    total = len(rows)
    n_drop = sum(len(v) for v in drop.values())
    n_kon = sum(1 for _c, a in rows if a["konflikt"])
    n_kal = sum(1 for _c, a in rows if a["form"] != "einzel" and a["raus"] and not a["will"])
    print(f"Modus: {cfg['mode']} | Karten (nicht 'raus'): {total}")
    print(f"würden aussortiert: {n_drop} | Konflikt (bleiben): {n_kon} | Kalender/Sammelseite mit Raus-Treffer (bleiben): {n_kal}")
    for name, lst in sorted(drop.items(), key=lambda kv: -len(kv[1])):
        ex = "; ".join((c.get("prize") or c["title"])[:40] for c in lst[:3])
        print(f"{len(lst):4d}  {name}  |  {ex}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
