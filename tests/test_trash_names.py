"""Trash-entry naming: always within the name limit, extension kept, never overwrites. Platform-independent."""
from __future__ import annotations

import unittest

from agent.tools.path_rules import MAX_NAME_LENGTH, leaf_name_problem, trash_entry_name

STAMP = "20261218-090000"
TOKEN = "abcd1234"


class TrashEntryNameTests(unittest.TestCase):
    def test_short_names_keep_full_original(self) -> None:
        self.assertEqual(trash_entry_name("report.docx", STAMP, TOKEN),
                         f"{STAMP}-{TOKEN}-report.docx")

    def test_long_names_fit_within_limit_and_keep_extension(self) -> None:
        original = "x" * 250 + ".pdf"
        name = trash_entry_name(original, STAMP, TOKEN)
        self.assertLessEqual(len(name), MAX_NAME_LENGTH)
        self.assertTrue(name.endswith(".pdf"))
        self.assertIsNone(leaf_name_problem(name))

    def test_name_at_exact_budget_is_untouched(self) -> None:
        prefix = f"{STAMP}-{TOKEN}-"
        original = "y" * (MAX_NAME_LENGTH - len(prefix))
        self.assertEqual(trash_entry_name(original, STAMP, TOKEN), prefix + original)

    def test_name_without_extension_is_trimmed(self) -> None:
        name = trash_entry_name("z" * 400, STAMP, TOKEN)
        self.assertLessEqual(len(name), MAX_NAME_LENGTH)

    def test_pathological_extension_still_fits(self) -> None:
        name = trash_entry_name("a." + "e" * 400, STAMP, TOKEN)
        self.assertLessEqual(len(name), MAX_NAME_LENGTH)

    def test_distinct_tokens_give_distinct_names(self) -> None:
        self.assertNotEqual(trash_entry_name("a.txt", STAMP, "11111111"),
                            trash_entry_name("a.txt", STAMP, "22222222"))


if __name__ == "__main__":
    unittest.main()
