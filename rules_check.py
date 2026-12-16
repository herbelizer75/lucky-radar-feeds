"""Hilfsskript für das Regelwerk (rules.json) und seinen Prüfkorpus (rules_corpus.json).

  python rules_check.py                       Zustand des Korpus: Treffer/Fehltreffer je Regel
  python rules_check.py add REGEL match|nomatch "Satz"
                                              Satz in den Korpus aufnehmen (Fehlurteil zuerst hier eintragen, dann rules.json ändern)
  python rules_check.py impact                Wirkung einer Regeländerung auf alle gespeicherten Belegsätze (data/details.json):
                                              Sätze, die eine Regel früher getroffen hat und jetzt nicht mehr trifft

Hinweis: Gespeicherte Belegsätze sind auf 220 Zeichen gekürzt; sehr lange Treffer können deshalb scheinbar verloren gehen.

Ablauf bei einem falschen Urteil: Satz als nomatch (oder match) eintragen -> Test schlägt fehl -> Muster oder skip in
rules.json anpassen -> python -m unittest test_rules test_enrich -> rules_check.py impact ansehen.
"""
import json
import sys
from pathlib import Path

import enrich

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "rules_corpus.json"


def load_corpus():
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def hit(rule, sentence):
    return bool(enrich.find_rule(rule, [("Bedingungen", sentence)]))


def check(corpus):
    """Liste der Abweichungen: (regel, art, satz)."""
    bad = []
    for rule, v in corpus.items():
        if rule.startswith("_"):
            continue
        for s in v.get("match", []):
            if not hit(rule, s):
                bad.append((rule, "match fehlt", s))
        for s in v.get("nomatch", []):
            if hit(rule, s):
                bad.append((rule, "nomatch trifft", s))
    return bad


def impact():
    details = json.loads((ROOT / "data" / "details.json").read_text(encoding="utf-8"))
    lost, total = {}, 0
    for d in details.values():
        for rule, e in (d.get("ev") or {}).items():
            total += 1
            if not hit(rule, e["satz"]):
                lost.setdefault(rule, set()).add(e["satz"])
    return lost, total


def main(argv):
    if len(argv) >= 5 and argv[1] == "add":
        _, _, rule, kind, sentence = argv[:5]
        if rule not in enrich.RULES or kind not in ("match", "nomatch"):
            sys.exit("Regel unbekannt oder Art nicht match/nomatch")
        c = load_corpus()
        lst = c.setdefault(rule, {"match": [], "nomatch": []}).setdefault(kind, [])
        if sentence not in lst:
            lst.append(sentence)
        CORPUS.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"aufgenommen: {rule} {kind} (trifft jetzt: {hit(rule, sentence)})")
        return
    if len(argv) >= 2 and argv[1] == "impact":
        lost, total = impact()
        print(f"{total} gespeicherte Belegsätze geprüft")
        for rule, ss in sorted(lost.items()):
            print(f"- {rule}: {len(ss)} Sätze treffen nicht mehr")
            for s in list(ss)[:5]:
                print("    ", s[:150])
        if not lost:
            print("keine Sätze verloren")
        return
    c = load_corpus()
    bad = check(c)
    n = sum(len(v.get("match", [])) + len(v.get("nomatch", [])) for k, v in c.items() if not k.startswith("_"))
    print(f"{n} Beispiele, {len(bad)} Abweichungen")
    for rule, art, s in bad:
        print(f"- {rule}: {art}: {s[:140]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv)
