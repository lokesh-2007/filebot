"""CMD routing, typo handling, and delete-vs-move safety in the single chat prompt.

These checks run on any platform: they exercise routing and proposal staging only, never a
real shell. Windows execution is covered by the Windows CI workflow (``windows-tests.yml``).
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.bot_runtime import BotRuntime
from agent.fast_router import FastRouter
from storage.db import Database

# Ordinary requests that merely *start* with a word that is also a CMD built-in. None of these
# may become a CMD/PowerShell proposal or a delete request.
PROSE = [
    "help me find my tax return", "help me", "help with my notes", "type up a summary of my notes",
    "copy of my resume, where is it", "set up a plan for my thesis", "path to success essay",
    "prompt ideas for a poem", "ver the file named notes.txt", "echo chamber essay outline",
    "hell of a week, find my notes", "three apples are on my desk", "tree pollen allergy notes",
    "where is my budget file", "where is the report", "where did I save the lab report",
    "where do I keep my invoices", "move my notes to documents", "move the report to my desktop",
    "remote control manual", "set the table for dinner", "type something nice about my team",
    "dir is short for director in my notes", "cd collection of old songs", "copy that idea",
    "list my goals for the semester", "hello there", "thanks, that helped",
]
NOT_ACTIONS = {"cmd", "powershell", "delete", "confirm_delete", "cancel_delete"}


class ProseIsNotACommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.router = FastRouter()

    def test_ordinary_requests_never_stage_commands_or_deletes(self) -> None:
        for prompt in PROSE:
            with self.subTest(prompt=prompt):
                self.assertNotIn(self.router.route(prompt), NOT_ACTIONS)
                self.assertIsNone(self.router.command_text(prompt))
                self.assertIsNone(self.router.command_text(prompt, shell="powershell"))

    def test_where_questions_are_file_searches(self) -> None:
        for prompt in ("where is my budget file", "where did I save the lab report",
                       "where do I keep my invoices"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "search")


class CommandRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.router = FastRouter()

    def test_real_commands_route_to_cmd_with_exact_text(self) -> None:
        cases = {
            "dir": "dir", "cmd: dir": "dir", "CMD> ipconfig": "ipconfig", "run ipconfig": "ipconfig",
            "whoami": "whoami", "tree C:\\Users": "tree C:\\Users", "cd Documents": "cd Documents",
            "mkdir reports": "mkdir reports", "ren a.txt b.txt": "ren a.txt b.txt",
            "copy a.txt b.txt": "copy a.txt b.txt", "move report.docx Documents": "move report.docx Documents",
            "cmd /c dir": "dir", "please run whoami": "whoami", "systeminfo": "systeminfo",
            "ipconfig /all": "ipconfig /all", "type notes.txt": "type notes.txt",
            "where notepad": "where notepad", "help dir": "help dir", "tasklist": "tasklist",
        }
        for prompt, command in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "cmd")
                self.assertEqual(self.router.command_text(prompt), command)

    def test_run_command_filler_words_are_not_part_of_the_command(self) -> None:
        for prompt in ("Run command whoami", "run the command whoami", "execute the cmd whoami"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.command_text(prompt), "whoami")

    def test_explicit_prefix_keeps_the_users_text_unmodified(self) -> None:
        self.assertEqual(self.router.command_text("cmd: echo hello world"), "echo hello world")
        self.assertEqual(self.router.command_text("cmd: help me find my file"), "help me find my file")

    def test_open_cmd_prompt_shows_help_not_a_command(self) -> None:
        for prompt in ("open cmd prompt", "cmd", "open comand prompt", "command prompt"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "cmd_help")


class TypoHandlingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.router = FastRouter()

    def test_near_misses_of_commands_and_actions_are_corrected(self) -> None:
        self.assertEqual(self.router.command_text("dri"), "dir")
        self.assertEqual(self.router.command_text("dirr C:\\Users"), "dir C:\\Users")
        self.assertEqual(self.router.route("serach invoices"), "search")
        self.assertEqual(self.router.route("opne notes.txt"), "open")
        self.assertEqual(self.router.route("summarzie notes.txt"), "read")
        self.assertTrue(self.router.is_summary_request("summarzie notes.txt"))
        self.assertEqual(self.router.route("delte report.docx"), "delete")
        self.assertEqual(self.router.delete_target("delte report.docx"), "report.docx")

    def test_valid_command_words_are_never_rewritten(self) -> None:
        for word in ("move", "copy", "ren", "rename", "mkdir", "type", "where", "set", "tree"):
            with self.subTest(word=word):
                self.assertEqual(self.router.normalize_action_typos(f"{word} a.txt b.txt"), f"{word} a.txt b.txt")

    def test_dotted_filenames_are_never_rewritten(self) -> None:
        self.assertEqual(self.router.delete_target("delete report.docx"), "report.docx")
        self.assertEqual(self.router.open_target("open dir.txt"), "dir.txt")
        self.assertEqual(self.router.normalize_action_typos("open delete.txt"), "open delete.txt")


class MoveIsNeverDeleteTests(unittest.TestCase):
    """Regression: ``move`` was "corrected" to ``remove`` and routed to the delete flow."""

    def setUp(self) -> None:
        self.router = FastRouter()

    def test_move_requests_do_not_reach_the_delete_flow(self) -> None:
        for prompt in ("move report.docx to Documents", "move my notes to documents",
                       "Move budget.xlsx into Archive", "please move old.txt somewhere safe"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(self.router.route(prompt), "delete")
                self.assertIsNone(self.router.delete_target(prompt))

    def test_only_real_destructive_words_route_to_delete(self) -> None:
        for prompt in ("delete report.docx", "remove report.docx", "trash old.txt", "delte report.docx"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.router.route(prompt), "delete")
        for prompt in ("remote report.docx", "removed report.docx", "trashed old.txt"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(self.router.route(prompt), "delete")

    def test_destructive_verbs_are_not_restored_from_other_words(self) -> None:
        # A different first letter or a two-edit distance must not turn a word into "delete".
        for prompt in ("felete report.docx", "deleted report.docx", "relete report.docx"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(
                    self.router.normalize_action_typos(prompt).split()[0].casefold(), "remove",
                )


class RuntimeStagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.db = Database(self.root / "filebot.sqlite3")
        self.db.initialize()
        self.runtime = BotRuntime({"index": {"roots": [str(self.root)]}}, self.db, object())

    def _no_model(self):
        return patch.object(self.runtime, "_prepare_prompt", side_effect=AssertionError("must not call model"))

    def test_questions_are_searched_not_staged_as_commands(self) -> None:
        with self._no_model(), patch.object(self.runtime, "search", return_value=[]) as search:
            self.runtime.ask("where is my budget file")
            self.runtime.ask("help me find my tax return")
        self.assertEqual(search.call_count, 2)
        self.assertEqual(self.db.pending_commands(), [])

    def test_move_request_never_creates_a_delete_confirmation(self) -> None:
        (self.root / "report.docx").write_text("x", encoding="utf-8")
        with patch.object(self.runtime, "_prepare_prompt", return_value=("chat", "x")), \
                patch.object(self.runtime, "_run_agent_with_context_recovery", return_value="ok"):
            self.runtime.ask("move report.docx to Documents")
        self.assertEqual(self.db.pending_file_deletes(), [])
        self.assertTrue((self.root / "report.docx").exists())

    def test_commands_stage_one_pending_row_with_the_exact_text_and_root_cwd(self) -> None:
        with self._no_model():
            for prompt in ("dir", "cmd: echo ready", "dri", "Run command whoami", "mkdir reports"):
                self.runtime.ask(prompt)
        rows = self.db.pending_commands()
        self.assertEqual([r["command"] for r in rows], ["dir", "echo ready", "dir", "whoami", "mkdir reports"])
        self.assertTrue(all(r["status"] == "pending" and r["shell"] == "cmd" for r in rows))
        self.assertTrue(all(Path(r["cwd"]) == self.root for r in rows))

    def test_blocked_commands_are_recorded_and_never_pending(self) -> None:
        with self._no_model():
            for prompt in ("cmd: dir & whoami", "cmd: del important.txt", "cmd: echo %PATH%",
                           "cmd: format c:", "cmd: dir > out.txt", "cmd: powershell -c ls"):
                answer = self.runtime.ask(prompt)
                with self.subTest(prompt=prompt):
                    self.assertIn("Blocked by FileBot's CMD policy; nothing ran", answer)
        self.assertEqual(self.db.pending_commands(), [])

    def test_multiline_and_oversized_commands_are_blocked(self) -> None:
        with self._no_model():
            self.assertIn("Blocked", self.runtime.ask("cmd: dir\nwhoami"))
            self.assertIn("Blocked", self.runtime.ask("cmd: echo " + "a" * 5000))
        self.assertEqual(self.db.pending_commands(), [])


if __name__ == "__main__":
    unittest.main()


class BareHelpAndProcessRoutingTests(unittest.TestCase):
    """Bare `help` must mean FileBot help (never a staged CMD `help`); process listing gets tasklist."""

    def setUp(self) -> None:
        self.router = FastRouter()

    def test_bare_help_routes_to_filebot_help_not_cmd(self) -> None:
        for text in ("help", "Help", "help?", "  help  ", "?"):
            self.assertEqual(self.router.route(text), "filebot_help", text)

    def test_process_listing_phrases_route_to_processes(self) -> None:
        for text in ("list running processes", "show running processes", "what's running",
                     "show me the running tasks", "list processes"):
            self.assertEqual(self.router.route(text), "processes", text)

    def test_help_prose_and_cmd_prompt_keep_their_existing_routes(self) -> None:
        self.assertNotEqual(self.router.route("help me find my tax return"), "filebot_help")
        self.assertNotEqual(self.router.route("help me"), "filebot_help")
        self.assertEqual(self.router.route("cmd"), "cmd_help")
        self.assertEqual(self.router.route("what files are in downloads"), "list")

    def test_help_routing_stages_nothing(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "tests") as directory:
            db = Database(Path(directory) / "state.sqlite3")
            db.initialize()
            runtime = BotRuntime.__new__(BotRuntime)  # routing-only check; no model or shell is started
            runtime.router = self.router
            runtime.db = db
            runtime.settings = {"index": {"roots": [directory]}}
            answer = BotRuntime.ask(runtime, "help")
            self.assertIn("FileBot", answer)
            with db.connect() as connection:
                staged = connection.execute("SELECT COUNT(*) FROM cmd_audit").fetchone()[0]
            self.assertEqual(staged, 0)


class ApprovalWordRoutingTests(unittest.TestCase):
    """Bare yes/no replies are decisions only for an exact approval word; prose never approves."""

    def setUp(self) -> None:
        self.router = FastRouter()

    def test_approval_words_map_to_approve(self) -> None:
        for text in ("yes", "Yes", "yes!", "ok", "okay.", "sure", "approve", "go ahead", "y", "do it"):
            self.assertEqual(self.router.approval_decision(text), "approve", text)

    def test_rejection_words_map_to_reject(self) -> None:
        for text in ("no", "No.", "cancel", "reject", "nope", "never mind", "stop"):
            self.assertEqual(self.router.approval_decision(text), "reject", text)

    def test_prose_and_mixed_replies_never_decide(self) -> None:
        for text in ("yes, but first find my notes", "no idea what that is", "yes move it to documents",
                     "ok so where is my budget", "", "  ", "maybe", "yesterday I wrote a poem"):
            self.assertIsNone(self.router.approval_decision(text), repr(text))
