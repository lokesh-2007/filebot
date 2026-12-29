"""Staged file operations end to end: routing, approval codes, undo, boundaries, and redaction.

Every file change goes through BotRuntime.ask with the real database, claim, and file code.
No model is involved, so these run on any platform.
"""
from __future__ import annotations

import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.bot_runtime import BotRuntime
from agent.fast_router import FastRouter
from executor.redact import redact
from storage.db import Database


class FakeEngine:
    def __init__(self, rows=None):
        self.rows = rows or []

    def search(self, query, limit=10):
        return list(self.rows)


class FileFlowBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "Root"
        self.root.mkdir()
        self.outside = Path(self._tmp.name).resolve() / "Outside"
        self.outside.mkdir()
        self.db = Database(Path(self._tmp.name).resolve() / "state.sqlite3")
        self.db.initialize()
        self.engine = FakeEngine()
        self.runtime = BotRuntime({"index": {"roots": [str(self.root)]}}, self.db, self.engine)
        self.addCleanup(self.runtime.close)

    def make(self, rel: str, text: str = "hello") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def code(reply: str) -> str:
        match = re.search(r"CONFIRM (?:DELETE )?([A-F0-9]{8})", reply)
        assert match, reply
        return match.group(1)


class RoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.router = FastRouter()

    def test_file_operation_phrasings_route_to_file_op(self) -> None:
        cases = {
            "move report.docx to Documents": ("move", "report.docx", "Documents"),
            "please move notes.txt into Archive": ("move", "notes.txt", "Archive"),
            "copy notes.txt to Backup": ("copy", "notes.txt", "Backup"),
            "rename old.txt to new.txt": ("rename", "old.txt", "new.txt"),
            "create folder Reports": ("mkdir", "", "Reports"),
            'make a new folder called "Photo Set"': ("mkdir", "", "Photo Set"),
        }
        for prompt, expected in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "file_op")
                self.assertEqual(self.router.file_op_parts(prompt), expected)

    def test_prose_is_never_a_file_operation(self) -> None:
        for prompt in ("copy of my resume, where is it", "I might copy that idea to my notes later",
                       "rename of the project is hard", "where did I move my notes to"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(self.router.route(prompt), "file_op")

    def test_move_of_a_missing_file_routes_to_file_op_but_stages_nothing(self) -> None:
        # The phrasing is a real file operation; the runtime refuses it because no such file exists.
        self.assertEqual(self.router.route("move my notes to documents"), "file_op")

    def test_bare_move_without_destination_keyword_is_still_a_command_proposal(self) -> None:
        self.assertEqual(self.router.route("move a.txt b.txt"), "cmd")

    def test_numbered_and_ordinal_actions(self) -> None:
        cases = {"open 2": ("open", 2), "read number 3": ("read", 3), "delete the first one": ("delete", 1),
                 "remove #4": ("delete", 4), "summarize 2": ("summarize", 2), "open last": ("open", -1)}
        for prompt, expected in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "ordinal")
                self.assertEqual(self.router.ordinal_action(prompt), expected)

    def test_undo_and_typed_codes(self) -> None:
        self.assertEqual(self.router.route("undo"), "undo")
        self.assertEqual(self.router.route("undo that"), "undo")
        self.assertEqual(self.router.route("CONFIRM 1a2b3c4d"), "typed_code")
        self.assertEqual(self.router.typed_code("cancel 1a2b3c4d"), ("cancel", "1A2B3C4D"))
        self.assertIsNone(self.router.typed_code("confirm 1a2b3c4"))  # wrong length is not a code

    def test_existing_delete_and_chat_routes_are_unchanged(self) -> None:
        self.assertEqual(self.router.route("delete report.docx"), "delete")
        self.assertEqual(self.router.route("help"), "filebot_help")
        self.assertEqual(self.router.route("open notes.txt"), "open")
        self.assertEqual(self.router.route("yes"), "chat")  # approval words are handled in the runtime


class MoveCopyRenameTests(FileFlowBase):
    def test_move_of_a_missing_file_stages_nothing(self) -> None:
        (self.root / "Dest").mkdir()
        reply = self.runtime.ask("move my notes to Dest")
        self.assertIn("Nothing changed", reply)
        self.assertEqual(self.db.pending_file_ops(), [])

    def test_move_stages_then_confirm_moves_and_undo_restores(self) -> None:
        src = self.make("report.docx", "quarterly")
        (self.root / "Documents").mkdir()
        staged = self.runtime.ask("move report.docx to Documents")
        self.assertIn("Nothing has been moved yet", staged)
        self.assertTrue(src.exists())
        token = self.code(staged)
        done = self.runtime.ask(f"CONFIRM {token}")
        self.assertIn("Done.", done)
        moved = self.root / "Documents" / "report.docx"
        self.assertFalse(src.exists())
        self.assertEqual(moved.read_text(encoding="utf-8"), "quarterly")
        undone = self.runtime.ask("undo")
        self.assertIn("Undone", undone)
        self.assertTrue(src.exists())
        self.assertFalse(moved.exists())

    def test_copy_keeps_the_original_and_undo_moves_the_copy_to_trash(self) -> None:
        src = self.make("notes.txt", "copy me")
        (self.root / "Backup").mkdir()
        token = self.code(self.runtime.ask("copy notes.txt to Backup"))
        self.runtime.ask(f"CONFIRM {token}")
        copied = self.root / "Backup" / "notes.txt"
        self.assertEqual(copied.read_text(encoding="utf-8"), "copy me")
        self.assertTrue(src.exists())
        self.assertIn("Undone", self.runtime.ask("undo"))
        self.assertFalse(copied.exists())
        self.assertTrue(any((self.root / ".filebot_trash").iterdir()))

    def test_rename_in_place_and_undo(self) -> None:
        src = self.make("old.txt", "x")
        token = self.code(self.runtime.ask("rename old.txt to new.txt"))
        self.runtime.ask(f"CONFIRM {token}")
        self.assertFalse(src.exists())
        self.assertTrue((self.root / "new.txt").exists())
        self.runtime.ask("undo")
        self.assertTrue(src.exists())

    def test_rename_refuses_a_path_and_keeps_the_folder(self) -> None:
        self.make("old.txt")
        reply = self.runtime.ask("rename old.txt to Archive/new.txt")
        self.assertIn("plain file name", reply)
        self.assertTrue((self.root / "old.txt").exists())

    def test_create_folder_then_undo_removes_it_only_if_empty(self) -> None:
        token = self.code(self.runtime.ask("create folder Reports"))
        self.assertFalse((self.root / "Reports").exists())
        self.runtime.ask(f"CONFIRM {token}")
        self.assertTrue((self.root / "Reports").is_dir())
        self.make("Reports/keep.txt")
        self.assertIn("not empty", self.runtime.ask("undo"))
        self.assertTrue((self.root / "Reports").is_dir())

    def test_no_overwrite_when_the_destination_exists(self) -> None:
        self.make("report.txt", "new")
        self.make("Documents/report.txt", "existing")
        (self.root / "Documents").mkdir(exist_ok=True)
        reply = self.runtime.ask("move report.txt to Documents")
        self.assertIn("already exists", reply)
        self.assertEqual((self.root / "Documents" / "report.txt").read_text(encoding="utf-8"), "existing")

    def test_source_changed_after_staging_is_refused(self) -> None:
        src = self.make("data.txt", "short")
        (self.root / "Archive").mkdir()
        token = self.code(self.runtime.ask("move data.txt to Archive"))
        src.write_text("this content is now longer than it was", encoding="utf-8")
        reply = self.runtime.ask(f"CONFIRM {token}")
        self.assertIn("changed after confirmation", reply)
        self.assertTrue(src.exists())
        self.assertFalse((self.root / "Archive" / "data.txt").exists())

    def test_destination_outside_the_roots_is_refused_at_staging(self) -> None:
        self.make("a.txt")
        reply = self.runtime.ask(f'move a.txt to "{self.outside}"')
        self.assertIn("Nothing changed", reply)
        self.assertEqual(self.db.pending_file_ops(), [])
        self.assertTrue((self.root / "a.txt").exists())

    def test_traversal_out_of_roots_is_refused(self) -> None:
        self.make("a.txt")
        reply = self.runtime.ask("move a.txt to ../Outside")
        self.assertIn("Nothing changed", reply)
        self.assertTrue((self.root / "a.txt").exists())
        self.assertEqual(self.db.pending_file_ops(), [])

    def test_file_created_at_the_destination_after_staging_is_not_overwritten(self) -> None:
        src = self.make("race.txt", "mine")
        (self.root / "Dest").mkdir()
        token = self.code(self.runtime.ask("move race.txt to Dest"))
        (self.root / "Dest" / "race.txt").write_text("appeared later", encoding="utf-8")
        reply = self.runtime.ask(f"CONFIRM {token}")
        self.assertIn("already exists", reply)
        self.assertTrue(src.exists())
        self.assertEqual((self.root / "Dest" / "race.txt").read_text(encoding="utf-8"), "appeared later")

    def test_second_layer_refuses_a_destination_outside_the_roots(self) -> None:
        # The folder resolver already refuses outside destinations before staging; this checks the
        # independent guard that runs again at planning time for any future caller.
        from agent.tools.file_ops_tool import FileOpsTool
        tool = FileOpsTool(self.db, roots=[str(self.root)])
        with self.assertRaises(PermissionError):
            tool._checked_new_path(self.outside / "escape.txt")

    def test_a_code_works_once_and_cancel_stops_it(self) -> None:
        self.make("a.txt")
        (self.root / "Dest").mkdir()
        token = self.code(self.runtime.ask("move a.txt to Dest"))
        self.assertIn("Canceled", self.runtime.ask(f"CANCEL {token}"))
        self.assertIn("invalid, expired", self.runtime.ask(f"CONFIRM {token}"))
        self.assertTrue((self.root / "a.txt").exists())

        self.make("b.txt")
        token = self.code(self.runtime.ask("move b.txt to Dest"))
        self.runtime.ask(f"CONFIRM {token}")
        self.assertIn("invalid, expired", self.runtime.ask(f"CONFIRM {token}"))

    def test_expired_code_cannot_run(self) -> None:
        self.make("a.txt")
        (self.root / "Dest").mkdir()
        token = self.code(self.runtime.ask("move a.txt to Dest"))
        with self.db.connect() as connection:
            connection.execute("UPDATE file_op_audit SET expires_at=? WHERE token=?", (time.time() - 5, token))
        self.assertIn("invalid, expired", self.runtime.ask(f"CONFIRM {token}"))
        self.assertTrue((self.root / "a.txt").exists())


class ApprovalWordTests(FileFlowBase):
    def test_bare_yes_confirms_the_single_pending_change(self) -> None:
        self.make("a.txt")
        (self.root / "Dest").mkdir()
        self.runtime.ask("move a.txt to Dest")
        self.assertIn("Done.", self.runtime.ask("yes"))
        self.assertTrue((self.root / "Dest" / "a.txt").exists())

    def test_bare_no_cancels_the_single_pending_change(self) -> None:
        self.make("a.txt")
        (self.root / "Dest").mkdir()
        self.runtime.ask("move a.txt to Dest")
        self.assertIn("Canceled", self.runtime.ask("no"))
        self.assertTrue((self.root / "a.txt").exists())

    def test_bare_yes_with_several_pending_changes_is_refused(self) -> None:
        self.make("a.txt")
        self.make("b.txt")
        (self.root / "Dest").mkdir()
        self.runtime.ask("move a.txt to Dest")
        self.runtime.ask("move b.txt to Dest")
        self.assertIn("won't guess", self.runtime.ask("yes"))
        self.assertTrue((self.root / "a.txt").exists() and (self.root / "b.txt").exists())

    def test_bare_yes_with_nothing_pending_is_not_an_action(self) -> None:
        self.runtime.settings["models"] = {"ollama": {"base_url": "http://127.0.0.1:9", "model": "test"}}
        with patch.object(self.runtime, "_check_ollama_ready"), \
                patch.object(self.runtime, "_run_agent", return_value="Nothing to approve."):
            reply = self.runtime.ask("yes")
        self.assertNotIn("Done.", reply)
        self.assertNotIn("Moved", reply)


class DeleteToTrashTests(FileFlowBase):
    def test_delete_goes_to_trash_and_undo_restores_it(self) -> None:
        target = self.make("Project Notes.txt", "keep")
        staged = self.runtime.ask('delete "Project Notes.txt"')
        self.assertIn(".filebot_trash", staged)
        self.runtime.ask(f"CONFIRM DELETE {self.code(staged)}")
        self.assertFalse(target.exists())
        trashed = list((self.root / ".filebot_trash").iterdir())
        self.assertEqual(len(trashed), 1)
        self.assertEqual(trashed[0].read_text(encoding="utf-8"), "keep")
        self.assertIn("Undone", self.runtime.ask("undo"))
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_undo_refuses_when_the_original_name_is_back_in_use(self) -> None:
        target = self.make("a.txt", "one")
        self.runtime.ask(f"CONFIRM DELETE {self.code(self.runtime.ask('delete a.txt'))}")
        target.write_text("someone else's new file", encoding="utf-8")
        self.assertIn("nothing was overwritten", self.runtime.ask("undo"))
        self.assertEqual(target.read_text(encoding="utf-8"), "someone else's new file")


class OrdinalActionTests(FileFlowBase):
    def test_delete_second_result_stages_exactly_that_file(self) -> None:
        first = self.make("one.txt")
        second = self.make("two.txt")
        self.engine.rows = [{"path": str(first), "snippet": "a"}, {"path": str(second), "snippet": "b"}]
        self.runtime.search("anything")
        staged = self.runtime.ask("delete the second one")
        self.assertIn(str(second), staged)
        self.assertNotIn(str(first), staged)

    def test_out_of_range_and_no_list_change_nothing(self) -> None:
        self.assertIn("Search or list files first", self.runtime.ask("open 2"))
        self.engine.rows = [{"path": str(self.make("only.txt")), "snippet": "x"}]
        self.runtime.search("q")
        self.assertIn("no number 5", self.runtime.ask("delete 5"))
        self.assertTrue((self.root / "only.txt").exists())


class RedactionTests(unittest.TestCase):
    def test_common_secret_shapes_are_redacted_and_ordinary_text_is_not(self) -> None:
        text = ("password=hunter2 api_key: 'abc123' Authorization: Bearer abcdefghijklmnop1234 "
                "AKIAABCDEFGHIJKLMNOP ghp_" + "a" * 36 + " normal output 42")
        out = redact(text)
        for secret in ("hunter2", "abc123", "abcdefghijklmnop1234", "AKIAABCDEFGHIJKLMNOP", "a" * 36):
            self.assertNotIn(secret, out)
        self.assertIn("normal output 42", out)
        self.assertIn("password=[REDACTED]", out)

    def test_private_key_block_is_removed(self) -> None:
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAK\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(redact(pem), "[REDACTED]")

    def test_stored_command_output_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "s.sqlite3")
            db.initialize()
            pid = db.stage_command("echo hi", directory, "t", "gated")
            db.decide_command(pid, True)
            db.claim_approved_command(pid)
            db.finish_command(pid, 0, "token=supersecretvalue123\nok", "")
            record = db.command_record(pid)
            self.assertNotIn("supersecretvalue123", record["stdout_tail"])
            self.assertIn("ok", record["stdout_tail"])


if __name__ == "__main__":
    unittest.main()
