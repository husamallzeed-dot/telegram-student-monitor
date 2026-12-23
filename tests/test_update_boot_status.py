from __future__ import annotations

import unittest

from main import parse_ls_remote, update_available


class TestUpdateCheck(unittest.TestCase):
    def test_update_available_only_when_both_known_and_differ(self) -> None:
        self.assertTrue(update_available("abc123", "def456"))
        self.assertFalse(update_available("abc123", "abc123"))
        self.assertFalse(update_available("", "def456"))
        self.assertFalse(update_available("abc123", ""))
        self.assertFalse(update_available("", ""))

    def test_parse_ls_remote(self) -> None:
        out = "abc123\trefs/heads/main\n"
        self.assertEqual(parse_ls_remote(out), "abc123")
        self.assertEqual(parse_ls_remote(""), "")
        self.assertEqual(parse_ls_remote("xyz\trefs/heads/other\n"), "")


if __name__ == "__main__":
    unittest.main()
