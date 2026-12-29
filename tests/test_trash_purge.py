"""Listing and permanently emptying the .filebot_trash folders: approval, scope, and irreversibility."""
from __future__ import annotations

import os
import re
import time
import unittest
from pathlib import Path

from agent.fast_router import FastRouter
from tests.test_file_flows import FileFlowBase


class TrashRoutingTests(unittest.TestCase):
    def test_trash_phrasings_are_not_deletes(self) -> None:
        router = FastRouter()
        for prompt in ("empty trash", "Purge my trash folders permanently", "clear the trash bin"):
            with self.subTest(prompt=prompt):
                self.assertEqual(router.route(prompt), "purge_trash")
        for prompt in ("show trash", "what is in trash", "list my trash"):
            with self.subTest(prompt=prompt):
                self.assertEqual(router.route(prompt), "list_trash")
        self.assertEqual(router.route("trash old.txt"), "delete")


class TrashPurgeTests(FileFlowBase):
    def trash_dir(self) -> Path:
        return self.root / ".filebot_trash"

    def put_in_trash(self, name: str, text: str = "old") -> Path:
        self.trash_dir().mkdir(exist_ok=True)
        path = self.trash_dir() / name
        path.write_text(text, encoding="utf-8")
        return path

    def code(self, reply: str) -> str:
        match = re.search(r"CONFIRM ([A-F0-9]{8})", reply)
        assert match, reply
        return match.group(1)

    def test_empty_trash_when_nothing_is_there(self) -> None:
        self.assertIn("already empty", self.runtime.ask("empty trash"))
        self.assertEqual(self.db.pending_trash_purges(), [])

    def test_list_shows_items_without_changing_anything(self) -> None:
        self.put_in_trash("a.txt", "12345")
        reply = self.runtime.ask("show trash")
        self.assertIn("1 item(s)", reply)
        self.assertIn("a.txt", reply)
        self.assertTrue((self.trash_dir() / "a.txt").exists())

    def test_empty_trash_warns_stages_and_deletes_only_after_confirmation(self) -> None:
        item = self.put_in_trash("old.txt")
        keep = self.make("keep.txt", "live file")
        reply = self.runtime.ask("empty trash")
        self.assertIn("PERMANENTLY", reply)
        self.assertIn("cannot be undone", reply)
        self.assertTrue(item.exists())
        token = self.code(reply)
        self.assertIn("Permanently deleted 1", self.runtime.ask(f"CONFIRM {token}"))
        self.assertFalse(item.exists())
        self.assertTrue(keep.exists(), "files outside the trash folder must never be touched")

    def test_purge_is_not_undoable(self) -> None:
        self.put_in_trash("gone.txt")
        self.runtime.ask(f"CONFIRM {self.code(self.runtime.ask('empty trash'))}")
        self.assertIn("nothing recent to undo", self.runtime.ask("undo"))

    def test_changed_trash_after_staging_refuses_and_removes_nothing(self) -> None:
        first = self.put_in_trash("first.txt")
        token = self.code(self.runtime.ask("empty trash"))
        self.put_in_trash("late.txt", "arrived after confirmation")
        reply = self.runtime.ask(f"CONFIRM {token}")
        self.assertIn("changed after confirmation", reply)
        self.assertTrue(first.exists())
        self.assertTrue((self.trash_dir() / "late.txt").exists())

    def test_cancel_keeps_everything(self) -> None:
        item = self.put_in_trash("keep.txt")
        token = self.code(self.runtime.ask("empty trash"))
        self.assertIn("Canceled. The trash was not emptied.", self.runtime.ask(f"CANCEL {token}"))
        self.assertTrue(item.exists())

    def test_expired_code_cannot_purge(self) -> None:
        item = self.put_in_trash("old.txt")
        token = self.code(self.runtime.ask("empty trash"))
        with self.db.connect() as connection:
            connection.execute("UPDATE trash_purge_audit SET expires_at=? WHERE token=?", (time.time() - 5, token))
        self.assertIn("invalid, expired", self.runtime.ask(f"CONFIRM {token}"))
        self.assertTrue(item.exists())

    def test_a_symlink_inside_the_trash_is_removed_without_touching_its_target(self) -> None:
        target = self.make("target.txt", "must survive")
        self.trash_dir().mkdir(exist_ok=True)
        link = self.trash_dir() / "link"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this platform")
        self.runtime.ask(f"CONFIRM {self.code(self.runtime.ask('empty trash'))}")
        self.assertFalse(link.is_symlink())
        self.assertTrue(target.exists(), "removing a link must never follow it")

    def test_a_wrong_code_never_purges_a_pending_purge(self) -> None:
        item = self.put_in_trash("old.txt")
        self.runtime.ask("empty trash")
        self.assertIn("invalid, expired", self.runtime.ask("CONFIRM 00000000"))
        self.assertTrue(item.exists())

    def test_the_purge_never_removes_anything_outside_a_trash_folder(self) -> None:
        from unittest.mock import patch
        from agent.tools import file_ops_tool
        outside = self.make("live.txt", "must survive")
        item = self.put_in_trash("old.txt")
        real = file_ops_tool.trash_manifest(self.runtime.settings["index"]["roots"])
        forged = real + [(outside, outside.stat().st_size, outside.stat().st_mtime_ns)]
        fingerprint = file_ops_tool.manifest_fingerprint(forged)
        with patch.object(file_ops_tool, "trash_manifest", return_value=forged):
            removed = file_ops_tool.purge_trash(self.runtime.settings["index"]["roots"], fingerprint)
        self.assertTrue(outside.exists(), "a forged entry outside the trash must be refused")
        self.assertFalse(item.exists())
        self.assertEqual(removed, 1)

    def test_bare_yes_answers_a_single_pending_purge(self) -> None:
        item = self.put_in_trash("old.txt")
        self.runtime.ask("empty trash")
        self.assertIn("Permanently deleted", self.runtime.ask("yes"))
        self.assertFalse(item.exists())

    def test_bare_yes_refuses_to_guess_between_a_purge_and_a_move(self) -> None:
        item = self.put_in_trash("old.txt")
        self.make("move-me.txt")
        (self.root / "Dest").mkdir()
        self.runtime.ask("empty trash")
        self.runtime.ask("move move-me.txt to Dest")
        self.assertIn("won't guess", self.runtime.ask("yes"))
        self.assertTrue(item.exists())
        self.assertTrue((self.root / "move-me.txt").exists())


if __name__ == "__main__":
    unittest.main()
