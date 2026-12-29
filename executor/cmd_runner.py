"""The only module allowed to start a Windows command, and only after approval."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from executor.policy_engine import PolicyEngine, BINARY_PACKAGE_COMMAND
from storage.db import Database
from executor.redact import redact

_OUTPUT_TAIL_BYTES = 64 * 1024


def _package_argv(command: str, base_prefix: str | Path) -> list[str] | None:
    """Resolve an approved package request without using CMD or PATH lookup."""
    if not BINARY_PACKAGE_COMMAND.fullmatch(command.strip()):
        return None
    interpreter = Path(base_prefix) / "python.exe"
    if not interpreter.is_file():
        raise FileNotFoundError(f"Python interpreter is unavailable: {interpreter}")
    package = command.strip().split()[-1]
    return [str(interpreter), "-m", "pip", "install", "--user",
            "--only-binary=:all:", "--", package]


def _read_output_tail(stream: object, limit: int = _OUTPUT_TAIL_BYTES) -> bytes:
    """Drain a subprocess pipe while retaining only its last ``limit`` bytes."""
    if limit < 1:
        raise ValueError("output tail limit must be positive")
    tail = bytearray()
    while True:
        chunk = stream.read(4096)  # type: ignore[attr-defined]
        if not chunk:
            return bytes(tail)
        tail.extend(chunk)
        if len(tail) > limit:
            del tail[:len(tail) - limit]


class CommandRunner:
    """Execute one explicitly approved audit row with bounded runtime/output."""
    def __init__(self, db: Database, timeout: int = 30,
                 policy_path: str | Path | None = None,
                 system_root: str | Path | None = None,
                 package_timeout: int = 300) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.db, self.timeout = db, timeout
        if not 1 <= package_timeout <= 900:
            raise ValueError("package_timeout must be between 1 and 900 seconds")
        self.package_timeout = package_timeout
        self.policy_path = Path(policy_path) if policy_path else Path(__file__).resolve().parents[1] / "config" / "cmd_policy.yaml"
        # ``system_root`` is a test seam: production always resolves %SystemRoot%.
        self._system_root = str(system_root) if system_root is not None else None
        self._state_lock = threading.Lock()
        self._active: subprocess.Popen | None = None
        self._active_id: str | None = None
        self._cancel_requested = threading.Event()

    def cancel(self, proposal_id: str | None = None) -> bool:
        """Ask the currently running approved command to stop; never starts or approves anything."""
        with self._state_lock:
            if self._active is None or (proposal_id is not None and proposal_id != self._active_id):
                return False
            self._cancel_requested.set()
            return True

    @staticmethod
    def _terminate_tree(process: subprocess.Popen, system32: Path) -> None:
        """Stop the shell *and its children*; killing only cmd.exe leaves e.g. ping -t running."""
        if os.name == "nt":
            taskkill = system32 / "taskkill.exe"
            if taskkill.is_file():
                try:
                    subprocess.run(
                        [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (OSError, ProcessLookupError):
                pass
        try:
            process.kill()
        except OSError:
            pass

    def execute(self, proposal_id: str) -> tuple[int, str, str]:
        """Run a staged row only if its database status is exactly approved."""
        row = self.db.claim_approved_command(proposal_id)
        if row is None:
            raise PermissionError("Command must have an explicit approved audit record")
        shell = str(row["shell"] or "cmd")
        try:
            current_risk = PolicyEngine(self.policy_path).classify(str(row["command"]), shell=shell)
        except Exception as exc:
            message = f"Could not verify the current command policy: {exc}"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message[-4000:]
        if current_risk == "blocked" or current_risk != row["risk_level"]:
            message = "Command is no longer allowed by the current policy"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message
        system_root = self._system_root if self._system_root is not None else os.environ.get("SystemRoot")
        system32 = Path(system_root) / "System32" if system_root else None
        if system32 is None or not system32.is_dir():
            message = "Windows System32 command processor is unavailable"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message

        command = str(row["command"])
        request_timeout = (
            self.package_timeout if shell == "cmd" and BINARY_PACKAGE_COMMAND.fullmatch(command.strip())
            else self.timeout
        )
        if shell == "cmd" and BINARY_PACKAGE_COMMAND.fullmatch(command.strip()):
            try:
                argv = _package_argv(command, sys.base_prefix)
                assert argv is not None
            except (OSError, ValueError) as exc:
                message = str(exc)
                self.db.finish_command(proposal_id, 127, "", message)
                return 127, "", message[-4000:]
            executable = Path(argv[0])
            external_read_only = False
        elif shell == "powershell":
            executable = system32 / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            argv = [str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
            external_read_only = False
        elif shell == "cmd":
            executable = system32 / "cmd.exe"
            argv = [str(executable), "/d", "/s", "/c", command]
            external_read_only = bool(re.match(
                r"^\s*(?:where|whoami|systeminfo|ipconfig|tasklist)(?:\s|$)", command, re.IGNORECASE
            ))
        else:
            message = "This terminal shell is not supported"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message
        if not executable.is_file():
            message = f"Windows {shell} executable is unavailable"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message
        # Prevent a user folder or a modified PATH from shadowing approved
        # Windows utilities. These built-ins do not need the proposed cwd.
        cwd = system32 if external_read_only else (Path(row["cwd"]).expanduser() if row["cwd"] else Path.home())
        if not cwd.is_dir():
            message = "Command working directory is not an existing directory"
            self.db.finish_command(proposal_id, 126, "", message)
            return 126, "", message
        readers: list[threading.Thread] = []
        output: dict[str, bytes] = {}
        popen_options: dict[str, object] = (
            {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt"
            else {"start_new_session": True}  # lets tests (and Linux dev runs) kill the whole group
        )
        cancelled = False
        try:
            process = subprocess.Popen(
                argv,
                cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                **popen_options,
            )
            assert process.stdout is not None and process.stderr is not None
            with self._state_lock:
                self._cancel_requested.clear()
                self._active, self._active_id = process, proposal_id
            for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
                reader = threading.Thread(
                    target=lambda key=name, pipe=stream: output.__setitem__(key, _read_output_tail(pipe)),
                    name=f"FileBot-{shell}-{name}", daemon=True,
                )
                readers.append(reader)
                reader.start()
            deadline = time.monotonic() + request_timeout
            timed_out = False
            while True:
                remaining = deadline - time.monotonic()
                try:
                    code = process.wait(timeout=max(0.0, min(0.1, remaining)))
                    break
                except subprocess.TimeoutExpired:
                    if self._cancel_requested.is_set():
                        cancelled = True
                    elif remaining <= 0:
                        timed_out = True
                    else:
                        continue
                    self._terminate_tree(process, system32)
                    process.wait()
                    code = 130 if cancelled else 124
                    break
            for reader in readers:
                reader.join(timeout=2)
            for stream in (process.stdout, process.stderr):
                stream.close()
            stdout = output.get("stdout", b"").decode("utf-8", errors="replace")
            stderr = output.get("stderr", b"").decode("utf-8", errors="replace")
            if timed_out:
                stderr = f"Command timed out after {request_timeout}s" + (f"\n{stderr}" if stderr else "")
            elif cancelled:
                stderr = "Command stopped by the user" + (f"\n{stderr}" if stderr else "")
        except OSError as exc:
            stdout, stderr, code = "", str(exc), 127
        finally:
            with self._state_lock:
                self._active, self._active_id = None, None
                self._cancel_requested.clear()
        self.db.finish_command(proposal_id, code, stdout, stderr)
        # Redact before the output reaches the chat, not only the audit table.
        return code, redact(stdout)[-4000:], redact(stderr)[-4000:]
