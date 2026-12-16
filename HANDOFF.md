# FileBot handoff: v4

Read this first. It records what changed in v4, what was verified, what was not, and what comes next.
v3's handoff (`HANDOFF-v3.md`) still describes the staged file-operation design; this file replaces it as
the current state.

## Core rules (unchanged, and tested)

1. The model proposes; the user approves. Nothing that changes files or runs a command runs without a
   SQLite record (`pending_actions`, `file_op_audit`, `file_delete_audit`, `trash_purge_audit`, `cmd_audit`),
   a one-time claim, a re-check of policy or of the file's size, mtime, or the trash contents, and an audit row.
   Deletes move into `<root>\.filebot_trash`; only an approved purge removes anything from it.
2. Deterministic first. `agent/fast_router.py` handles known phrasings before any model call. Each new
   phrasing has a rule and a test.
3. Idle is cheap. Models, embedders, and indexes load on demand and release after idle.
4. One brain, two front ends. Routing and approvals are in Python. Rust has no staged file operations yet
   (see "Not verified").

## What changed in v4

| Area | Change | Files |
|---|---|---|
| Trash purge | `empty trash` stages a permanent purge with item count and size; `CONFIRM <code>` removes only trash entries, only if the trash matches the staged snapshot | `storage/db.py` (`trash_purge_audit`, `stage_trash_purge`, `claim_trash_purge`, ...), `agent/tools/file_ops_tool.py` (`trash_manifest`, `manifest_fingerprint`, `purge_trash`), `agent/bot_runtime.py` |
| Trash listing | `show trash` lists items (read-only) | `agent/bot_runtime.py` (`_list_trash`) |
| Routing | `purge_trash` and `list_trash` run before the broad delete rule | `agent/fast_router.py` |
| Approval words | A bare yes/no also answers a single pending purge | `agent/bot_runtime.py` (`_approval_word_answer`) |
| Docs | CHANGELOG, AGENT.md, HANDOFF.md | as listed |
| Tests | `tests/test_trash_purge.py` (13 tests) | new |

Earlier v3 changes (staged moves, copies, renames, new folders, undo, numbered results, redaction,
`.filebot_trash` deletes) are unchanged. See `CHANGELOG.md`.

## Verification

- Linux, Python 3.12, `QT_QPA_PLATFORM=offscreen`:
  `python -m unittest discover -s tests` -> **258 run, OK, 10 skipped**. The skips are Windows-only checks.
- `python -m pyflakes agent ui executor storage daemon retrieval filebot_config.py tests scripts` -> clean.
- `python -m compileall -q .` -> clean.
- Mutation checks, each caught by a failing test:
  - purge manifest comparison removed
  - purge scope limited to trash folders removed (a forged entry outside the trash is now refused by test)
  - confirmation gate bypassed (a wrong code purges)
  - earlier v3 guards, as recorded in `HANDOFF-v3.md`

## Not verified

- **Windows.** Nothing in v4 ran on Windows. `scripts/setup.ps1` and `scripts/start.ps1` (edited in v3) have
  not been parsed or run here. Run `scripts\setup.ps1 -RunTests` on Windows first.
- **CMD and PowerShell execution**: real `cmd.exe`, `taskkill /T /F` tree termination, and PowerShell policy
  behaviour were not exercised. The runner tests use POSIX stand-ins.
- **DPI**: 100-200% scaling of the avatar and popover was not tested. The popover uses fixed widths.
- **Live Ollama**: model answers and offline fallback were tested with stubs only.
- **Rust (`rust/`)**: not compiled (no cargo here). It has no staged delete, move, undo, or purge code, so it
  is not at parity. Python is the supported desktop app.
- **Redaction** is pattern-based and is not a guarantee.
- **Purge on Windows**: `shutil.rmtree` and `unlink` on NTFS, locked files held by other programs, and
  read-only attributes were not tested. A locked file makes the purge fail for that item and is reported in
  the error; the audit row is marked failed.

## Next steps, in priority order

1. Run `scripts\setup.ps1 -RunTests` and a manual pass on Windows: staged moves, copies, renames, folder
   creation, delete then undo, empty trash (including a locked file), show trash, bare yes with one and with
   two pending changes.
2. DPI pass at 100%, 150%, and 200%; fix `ui/popover_card.py` and `ui/avatar_bubble.py` where layout breaks.
3. Retention for `.filebot_trash`: an optional age-based prompt (still approval-staged), not an automatic purge.
4. Decide Rust parity for staged file operations, or document Python as the only supported desktop app.
5. Show pending file changes and purges as approval cards in the popover, not only as chat text.

## Commands

From the project folder (`filebot`):

```powershell
scripts\setup.ps1 -RunTests          # install, prefetch, run the full suite
scripts\start.ps1                    # start hidden; -Console for a console window
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q .
```

On Linux (routing, policy, and file logic; no GUI or Windows APIs needed):

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

## Gotcha

Stale `__pycache__` can hide an edit made within the same second. If a test result contradicts the code you
just read, delete `__pycache__` and rerun before debugging further.
