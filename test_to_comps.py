import unittest

import to_comps


class Excluded(unittest.TestCase):
    def test_domain_and_subdomain(self):
        self.assertTrue(to_comps.is_excluded({"domain": "funke.fun"}, {"funke.fun"}))
        self.assertTrue(to_comps.is_excluded({"domain": "gewinn.funke.fun"}, {"funke.fun"}))
        self.assertFalse(to_comps.is_excluded({"domain": "notfunke.fun"}, {"funke.fun"}))

    def test_name_without_dot_matches_group(self):
        self.assertTrue(to_comps.is_excluded({"domain": "lecker.de", "org": "FUNKE Digital GmbH"}, {"funke"}))
        self.assertTrue(to_comps.is_excluded({"domain": "funke.fun", "org": None}, {"funke"}))
        self.assertFalse(to_comps.is_excluded({"domain": "lidl.de", "org": "Lidl"}, {"funke"}))

    def test_empty_entries_ignored(self):
        self.assertFalse(to_comps.is_excluded({"domain": "lidl.de"}, {"", None}))


if __name__ == "__main__":
    unittest.main()
