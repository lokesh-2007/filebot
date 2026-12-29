"""CommandRunner behaviour: results, claim/approval rules, policy rechecks, timeout, cancellation.

The real ``Popen``/reader-thread/timeout/cancel code runs here, but ``cmd.exe`` and
``powershell.exe`` are replaced by tiny POSIX shims under a fake ``SystemRoot``. That verifies the
runner's logic, not Windows CMD semantics; the Windows CI workflow (`windows-tests.yml`) covers the real shells.
"""
from __future__ import annotations

import os
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from executor.cmd_runner import CommandRunner
from storage.db import Database

ROOT = Path(__file__).resolve().parents[1]
POSIX = os.name != "nt"


def make_system_root(base: Path) -> Path:
    """A fake %SystemRoot% whose cmd.exe / powershell.exe run the command with /bin/sh."""
    system32 = base / "System32"
    (system32 / "WindowsPowerShell" / "v1.0").mkdir(parents=True)
    shims = {
        system32 / "cmd.exe": '#!/bin/sh\nshift 3\nexec /bin/sh -c "$1"\n',                    # /d /s /c <cmd>
        system32 / "WindowsPowerShell" / "v1.0" / "powershell.exe":
            '#!/bin/sh\nshift 4\nexec /bin/sh -c "$1"\n',  # -NoLogo -NoProfile -NonInteractive -Command <cmd>
    }
    for path, text in shims.items():
        path.write_text(text, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return base


def running_with(marker: str) -> list[int]:
    """PIDs of live ``sleep <duration>`` processes, matched on argv (not a substring of any
    command line, which would also match a wrapper shell whose script text contains the marker)."""
    duration = marker.split()[-1].encode()
    pids = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
            state = next((line.split()[1] for line in (entry / "status").read_bytes().splitlines()
                          if line.startswith(b"State:")), b"")
        except (OSError, IndexError):
            continue
        if len(argv) >= 2 and os.path.basename(argv[0]) == b"sleep" and argv[1] == duration and state != b"Z":
            pids.append(int(entry.name))
    return pids


@unittest.skipUnless(POSIX and Path("/proc").is_dir(), "POSIX shim harness; real shells are covered on Windows")
class CommandRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.cwd = self.base / "work"
        self.cwd.mkdir()
        self.db = Database(self.base / "state.sqlite3")
        self.db.initialize()
        self.system_root = make_system_root(self.base / "Windows")
        self.runner = CommandRunner(self.db, timeout=20, system_root=self.system_root)

    def approved(self, command: str, risk: str = "gated", *, shell: str = "cmd", cwd: Path | None = None) -> str:
        pid = self.db.stage_command(command, str(cwd or self.cwd), "test", risk, shell=shell)
        self.assertTrue(self.db.decide_command(pid, True))
        return pid

    # ---- execution results -------------------------------------------------------------
    def test_success_records_exit_zero_and_output_tail(self) -> None:
        pid = self.approved("echo hello")
        self.assertEqual(self.runner.execute(pid), (0, "hello\n", ""))
        record = self.db.command_record(pid)
        self.assertEqual((record["status"], record["exit_code"]), ("executed", 0))
        self.assertEqual(record["stdout_tail"], "hello\n")

    def test_nonzero_exit_and_stderr_are_reported_as_failed(self) -> None:
        pid = self.approved("ls /definitely/not/here")
        code, stdout, stderr = self.runner.execute(pid)
        self.assertNotEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertIn("definitely", stderr)
        self.assertEqual(self.db.command_record(pid)["status"], "failed")

    def test_powershell_rows_run_through_the_powershell_executable(self) -> None:
        # Get-Date passes the PowerShell policy; the shim hands it to /bin/sh, which reports
        # "not found" (127). That proves the powershell.exe path ran and the policy allowed it.
        pid = self.db.stage_command("Get-Date", str(self.cwd), "t", "read_only", shell="powershell")
        self.assertTrue(self.db.decide_command(pid, True))
        code, _stdout, stderr = self.runner.execute(pid)
        self.assertEqual(code, 127, stderr)

    def test_large_output_is_bounded_to_the_tail(self) -> None:
        pid = self.approved("seq 1 60000")
        code, stdout, _stderr = self.runner.execute(pid)
        self.assertEqual(code, 0)
        self.assertLessEqual(len(stdout), 4000)
        self.assertTrue(stdout.rstrip().endswith("60000"))
        self.assertLessEqual(len(self.db.command_record(pid)["stdout_tail"]), 4000)

    # ---- approval / claim rules ------------------------------------------------------------
    def test_pending_rejected_and_unknown_rows_never_run(self) -> None:
        pending = self.db.stage_command("echo no", str(self.cwd), "t", "gated")
        rejected = self.db.stage_command("echo no", str(self.cwd), "t", "gated")
        self.assertTrue(self.db.decide_command(rejected, False))
        with patch("executor.cmd_runner.subprocess.Popen") as popen:
            for proposal in (pending, rejected, "no-such-id"):
                with self.subTest(proposal=proposal), self.assertRaises(PermissionError):
                    self.runner.execute(proposal)
            popen.assert_not_called()

    def test_an_approved_command_runs_exactly_once(self) -> None:
        pid = self.approved("echo once")
        self.assertEqual(self.runner.execute(pid)[0], 0)
        with patch("executor.cmd_runner.subprocess.Popen") as popen, self.assertRaises(PermissionError):
            self.runner.execute(pid)
        popen.assert_not_called()

    def test_blocked_rows_cannot_be_approved(self) -> None:
        pid = self.db.stage_command("dir & whoami", str(self.cwd), "t", "blocked", "blocked")
        self.assertFalse(self.db.decide_command(pid, True))
        with self.assertRaises(PermissionError):
            self.runner.execute(pid)

    # ---- policy re-check at execution time -------------------------------------------------------
    def test_policy_tightened_after_approval_stops_the_command(self) -> None:
        policy = self.base / "policy.yaml"
        policy.write_text((ROOT / "config" / "cmd_policy.yaml").read_text(encoding="utf-8")
                          .replace("blocked:\n  # Explicit", "blocked:\n  - '\\becho\\b'\n  # Explicit", 1),
                          encoding="utf-8")
        runner = CommandRunner(self.db, timeout=20, policy_path=policy, system_root=self.system_root)
        pid = self.approved("echo hi")
        with patch("executor.cmd_runner.subprocess.Popen") as popen:
            code, _out, err = runner.execute(pid)
        self.assertEqual(code, 126)
        self.assertIn("no longer allowed", err)
        popen.assert_not_called()
        self.assertEqual(self.db.command_record(pid)["status"], "failed")

    def test_risk_level_that_no_longer_matches_policy_is_refused(self) -> None:
        pid = self.approved("echo hi", risk="read_only")  # current policy says gated
        with patch("executor.cmd_runner.subprocess.Popen") as popen:
            self.assertEqual(self.runner.execute(pid)[0], 126)
        popen.assert_not_called()

    def test_unreadable_policy_fails_closed(self) -> None:
        runner = CommandRunner(self.db, timeout=20, policy_path=self.base / "missing.yaml",
                               system_root=self.system_root)
        pid = self.approved("echo hi")
        with patch("executor.cmd_runner.subprocess.Popen") as popen:
            code, _out, err = runner.execute(pid)
        self.assertEqual(code, 126)
        self.assertIn("Could not verify the current command policy", err)
        popen.assert_not_called()

    def test_missing_working_directory_and_missing_shell_fail_closed(self) -> None:
        pid = self.approved("echo hi", cwd=self.base / "gone")
        self.assertEqual(self.runner.execute(pid)[0], 126)
        empty = CommandRunner(self.db, system_root=self.base / "nothing-here")
        self.assertEqual(empty.execute(self.approved("echo hi"))[0], 126)

    # ---- timeout and cancellation ------------------------------------------------------------------
    def test_timeout_kills_the_whole_process_tree(self) -> None:
        marker = "sleep 31.7"
        runner = CommandRunner(self.db, timeout=1, system_root=self.system_root)
        pid = self.approved(f"{marker}; echo done")
        started = time.monotonic()
        code, _out, err = runner.execute(pid)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(code, 124)
        self.assertIn("timed out after 1s", err)
        time.sleep(0.2)
        self.assertEqual(running_with(marker), [], "child process outlived the timeout")

    def test_cancel_stops_a_running_command_and_its_children(self) -> None:
        marker = "sleep 32.9"
        pid = self.approved(f"{marker}; echo done")
        result: list[tuple[int, str, str]] = []
        worker = threading.Thread(target=lambda: result.append(self.runner.execute(pid)))
        worker.start()
        deadline = time.monotonic() + 5
        while self.runner._active is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(self.runner._active)
        self.assertFalse(self.runner.cancel("some-other-proposal"))
        self.assertTrue(self.runner.cancel(pid))
        worker.join(10)
        self.assertFalse(worker.is_alive())
        code, _out, err = result[0]
        self.assertEqual(code, 130)
        self.assertIn("stopped by the user", err)
        record = self.db.command_record(pid)
        self.assertEqual((record["status"], record["exit_code"]), ("failed", 130))
        time.sleep(0.2)
        self.assertEqual(running_with(marker), [])
        self.assertFalse(self.runner.cancel(), "nothing is running any more")

    def test_cancel_with_nothing_running_does_not_poison_the_next_command(self) -> None:
        self.assertFalse(self.runner.cancel())
        self.assertEqual(self.runner.execute(self.approved("echo fine"))[0], 0)


@unittest.skipUnless(POSIX and Path("/proc").is_dir(), "POSIX shim harness; real shells are covered on Windows")
class StopButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, until, seconds: float = 8.0) -> None:
        deadline = time.monotonic() + seconds
        while not until() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_stop_button_cancels_only_the_approved_running_command(self) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QPushButton
        from ui.popover_card import PopoverCard

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            db = Database(base / "state.sqlite3")
            db.initialize()
            marker = "sleep 33.1"
            pid = db.stage_command(f"{marker}; echo done", str(base), "t", "gated")
            card = PopoverCard(engine=None, runtime=None, db=db)
            card.runner = CommandRunner(db, timeout=20, system_root=make_system_root(base / "Windows"))
            self.addCleanup(card.close)

            # Before approval nothing runs and Stop is not offered.
            self.assertFalse(card.stop_button.isVisibleTo(card))
            self.assertEqual(running_with(marker), [])

            approve = next(b for b in card.findChildren(QPushButton) if b.text() == "Approve")
            QTest.mouseClick(approve, Qt.MouseButton.LeftButton)
            self.pump(lambda: card.runner._active is not None)
            self.assertTrue(card.stop_button.isVisibleTo(card))
            self.assertTrue(card.stop_button.isEnabled())
            self.assertFalse(card.input.isEnabled(), "request controls stay locked while a command runs")

            QTest.mouseClick(card.stop_button, Qt.MouseButton.LeftButton)
            self.pump(lambda: card._command_task is None)
            self.assertEqual(db.command_record(pid)["exit_code"], 130)
            self.assertIn("stopped by the user", card.answer.toPlainText())
            self.assertFalse(card.stop_button.isVisibleTo(card))
            self.assertTrue(card.input.isEnabled())
            time.sleep(0.2)
            self.assertEqual(running_with(marker), [])


if __name__ == "__main__":
    unittest.main()
