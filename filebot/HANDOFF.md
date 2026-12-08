# FileBot handoff: v3

Read this first. It records what changed, what was verified, what was not, and what to do next.

## Core rules (unchanged, and tested)

1. The model proposes; the user approves. Nothing that changes files or runs a command runs without a
   SQLite record (`pending_actions` / `file_op_audit` / `file_delete_audit` / `cmd_audit`), a single-use
   claim, a re-check of policy or of the file's size and mtime, and an audit row. Deletes move to
   `<root>\.filebot_trash`; nothing is unlinked.
2. Deterministic first: `agent/fast_router.py` handles known phrasings before any model call. Each new
   phrasing has a rule and a unit test (`tests/test_file_flows.py`, `tests/test_command_routing.py`).
3. Idle is cheap: models, embedders and indexes load on demand and are released after idle; the watcher
   only enqueues into `dirty_queue`.
4. One brain, two front ends: routing and approval semantics are in Python. Rust does not yet implement
   staged file operations (see "Not verified").

## What changed in v3

| Area | Change | Files |
|---|---|---|
| Deletes | Moved to `<root>\.filebot_trash`; Recycle Bin shell call removed | `agent/tools/file_ops_tool.py`, `agent/bot_runtime.py`, `ui/popover_card.py` |
| File operations | Staged move, copy, rename, create folder with one-time codes and re-checks | `storage/db.py` (`file_op_audit`, `stage_file_op`, `claim_file_op`, ...), `agent/tools/file_ops_tool.py` (`plan_file_op`, `execute_file_op`) |
| Undo | `undo` reverses the last un-undone change; refuses unsafe reversals | `storage/db.py` (`last_undoable`, `mark_undone`), `agent/tools/file_ops_tool.py` (`undo_change`), `agent/bot_runtime.py` |
| Routing | New rules: file ops, undo, ordinals, typed codes; `file_op`/`undo`/`ordinal`/`typed_code` intents | `agent/fast_router.py` |
| Numbered results | Search results remembered; `open N`, `read N`, `delete N`, `summarize N` | `agent/bot_runtime.py` (`_last_results`, `_ordinal_answer`) |
| Approval words | Bare yes/no answers the single pending change; refuses to guess if several | `agent/bot_runtime.py` (`_approval_word_answer`) |
| Redaction | Secrets removed from command output before storage and display | `executor/redact.py` (new), `executor/cmd_runner.py`, `storage/db.py` |
| Indexing | `.filebot_trash` excluded from indexing and search | `config/settings.yaml`, `agent/bot_runtime.py` |
| UI wording | "Recycle Bin" wording replaced by trash wording | `ui/popover_card.py` |
| Scripts | Setup checks prefetch files, `-RunTests`; start refuses a second copy | `scripts/setup.ps1`, `scripts/start.ps1` |
| Docs | Changelog, AGENT.md, README.md, ROADMAP.md, this file | as listed |
| Tests | Recycle tests rewritten to real trash moves; 32 new flow tests | `tests/test_file_ops.py`, `tests/test_core.py`, `tests/test_lifecycle.py`, `tests/test_file_flows.py` (new) |

## Verification

- Linux, Python 3.12, `QT_QPA_PLATFORM=offscreen`:
  `python -m unittest discover -s tests` -> **245 run, OK, 10 skipped** (the skips are Windows-only
  checks: Explorer folder opening, `%SystemRoot%` System32 behaviour, OneDrive redirect, and similar).
- `python -m pyflakes agent ui executor storage daemon retrieval filebot_config.py tests scripts` -> clean.
- `python -m compileall -q .` -> clean.
- Mutation checks (remove one guard, confirm a test fails), all caught:
  - single-use claim removed -> 6 failures
  - destination root check removed (both layers) -> caught
  - changed-source check removed -> caught
  - overwrite check removed at execution -> caught
  - bare yes guessing among several pending changes -> caught

## Not verified (be explicit)

- **Windows.** Nothing in this session ran on Windows. `scripts/setup.ps1` and `scripts/start.ps1` were
  edited but could not be parsed or run (no PowerShell here). Run `scripts\setup.ps1 -RunTests` on a
  Windows machine before relying on them.
- **CMD/PowerShell execution**: real `cmd.exe`, `taskkill /T /F` tree termination, and PowerShell policy
  behaviour were not exercised. The runner tests use POSIX stand-ins for the shells.
- **DPI**: 100-200% scaling of the avatar and popover was not tested. The popover uses fixed widths
  (`WIDTH = 440`) and fixed minimum heights; expect layout issues at 200% until tested on hardware.
- **Live Ollama**: model answers, streaming, and offline fallback were tested with stubs only. Latency
  on CPU is a hardware issue (ROADMAP).
- **Rust (`rust/`)**: not compiled here (no cargo). It has no staged delete, move or undo code, so it does
  not yet match Python. The Python app is the supported desktop app until parity is proven.
- **Redaction** is pattern-based. It cannot know which values are secret. Do not rely on it as a
  guarantee.
- **Trash retention**: `.filebot_trash` grows until emptied by hand. No automatic purge exists.
- **Concurrency**: two simultaneous FileBot instances are blocked by the app's instance guard and the
  start script; a race between an external program editing a file and a staged change is covered only by
  the size and mtime re-check.

## Next steps, in priority order

1. Run `scripts\setup.ps1 -RunTests` and `scripts\start.ps1` on Windows; record the result here.
2. Hands-on checks on Windows: staged move/copy/rename/mkdir, delete to trash and undo, CONFIRM/CANCEL
   codes, a bare yes with one and with two pending changes, a shared folder open by another program.
3. DPI pass at 100%, 150%, and 200%; fix `ui/popover_card.py` and `ui/avatar_bubble.py` if the layout breaks.
4. Decide on Rust parity for staged file operations, or document Python as the only supported desktop app.
5. Add a `purge trash` action (approval-staged, like `empty trash`) and a retention setting.

## Commands

From the project folder (`filebot`):

```powershell
scripts\setup.ps1 -RunTests          # install, prefetch, run the full test suite
scripts\start.ps1                    # start hidden; -Console for a console window
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q .
```

On Linux (for routing, policy, and file logic; no GUI or Windows APIs needed):

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

## Gotcha

Stale `__pycache__` can hide an edit made within the same second. If a test result contradicts the code
you just read, delete `__pycache__` and rerun before debugging further.
