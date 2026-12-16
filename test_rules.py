import json
import re
import unittest

import enrich
import rules_check


class RulesFile(unittest.TestCase):
    def test_all_rules_present_and_compiled(self):
        data = json.loads(enrich.RULES_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data["rules"]), set(enrich.RULES))
        for key in ("cond", "neg", "social_title", "categories"):
            self.assertIn(key, data)
        for name in data.get("skip", {}):
            self.assertIn(name, enrich.RULES, f"skip für unbekannte Regel {name}")
        for _n, pattern in data["categories"]:
            re.compile(pattern)

    def test_corpus_rules_exist(self):
        for rule in rules_check.load_corpus():
            if not rule.startswith("_"):
                self.assertIn(rule, enrich.RULES)


class Corpus(unittest.TestCase):
    def test_examples_hold(self):
        bad = rules_check.check(rules_check.load_corpus())
        self.assertEqual(bad, [], "\n".join(f"{r}: {a}: {s[:120]}" for r, a, s in bad))

    def test_corpus_is_not_trivial(self):
        c = rules_check.load_corpus()
        self.assertGreaterEqual(sum(len(v.get("nomatch", [])) for k, v in c.items() if not k.startswith("_")), 30)


if __name__ == "__main__":
    unittest.main()
