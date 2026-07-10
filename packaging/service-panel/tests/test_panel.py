import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel


class TestRegistry(unittest.TestCase):
    def test_load_registry_returns_categories(self):
        reg = panel.load_registry()
        self.assertGreaterEqual(len(reg["categories"]), 5)

    def test_all_labels_unique_and_allowlisted(self):
        labels = panel.allowed_labels()
        self.assertIn("app.ourworlds.play-tunnel", labels)
        self.assertEqual(len(labels), len(set(labels)))

    def test_unknown_label_rejected(self):
        self.assertFalse(panel.is_allowed("com.evil.injected"))


if __name__ == "__main__":
    unittest.main()
