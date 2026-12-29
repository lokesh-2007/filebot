"""Windows-safe leaf-name rules (agent.tools.path_rules). Platform-independent."""
from __future__ import annotations

import unittest

from agent.tools.path_rules import MAX_NAME_LENGTH, leaf_name_problem


class LeafNameRuleTests(unittest.TestCase):
    def test_ordinary_names_pass(self) -> None:
        for name in ("notes.txt", "ok-file.md", "report.final.v2.txt", "com10.txt", "nullify.txt"):
            with self.subTest(name=name):
                self.assertIsNone(leaf_name_problem(name))

    def test_reserved_device_names_rejected_with_or_without_extension(self) -> None:
        for name in ("CON", "con.txt", "NUL", "nul.md", "aux.log", "PRN", "COM1.txt", "lpt9", "LPT1.tar.gz"):
            with self.subTest(name=name):
                self.assertIsNotNone(leaf_name_problem(name))

    def test_alternate_data_stream_syntax_rejected(self) -> None:
        self.assertIsNotNone(leaf_name_problem("notes.txt:hidden"))

    def test_forbidden_characters_rejected(self) -> None:
        for name in ('a<b', 'a>b', 'a"b', 'a|b', 'a?b', 'a*b', 'a\\b', 'a/b', "a\x01b"):
            with self.subTest(name=name):
                self.assertIsNotNone(leaf_name_problem(name))

    def test_trailing_dot_or_space_rejected(self) -> None:
        self.assertIsNotNone(leaf_name_problem("report.txt."))
        self.assertIsNotNone(leaf_name_problem("report "))

    def test_length_limit(self) -> None:
        self.assertIsNone(leaf_name_problem("a" * MAX_NAME_LENGTH))
        self.assertIsNotNone(leaf_name_problem("a" * (MAX_NAME_LENGTH + 1)))

    def test_dot_names_rejected(self) -> None:
        for name in ("", ".", ".."):
            with self.subTest(name=name):
                self.assertIsNotNone(leaf_name_problem(name))


if __name__ == "__main__":
    unittest.main()
