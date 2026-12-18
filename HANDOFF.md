# FileBot handoff: 0.6.15 (feature set v5)

Read this first. v5 supersedes the v4 handoff below. v4 remains a record of its own changes.

## Core rules (unchanged, and tested)

1. The model proposes; the user approves. Nothing that changes files or runs a command runs without a
   SQLite record, a one-time claim, a re-check of policy or file state, and an audit row.
2. Deterministic first. `agent/fast_router.py` handles known phrasings before any model call.
3. Idle is cheap. Models, embedders, and indexes load on demand and release after idle.
4. One brain, two front ends. Python is the supported desktop app for vNext. Rust is a conformance target.

## What changed in v5

| Area | Change | Files |
|---|---|---|
| Command policy | Command-word blocks for LOLBins and mass-delete tools | `config/cmd_policy.yaml` |
| Rust compatibility | No lookaround or backreferences in policy patterns; guard test | `config/cmd_policy.yaml`, `tests/test_policy_fixtures.py` |
| File names | Reserved names, stream syntax, trailing dot/space, length | `agent/tools/path_rules.py`, `agent/tools/file_ops_tool.py` |
| Redaction | Google, Slack, JWT, URL passwords | `executor/redact.py` |
| Tests | Policy fixtures, path rules, redaction golden | `tests/fixtures/policy_cases.json`, `tests/test_policy_fixtures.py`, `tests/test_path_rules.py`, `tests/test_redact_golden.py` |
| Repo hygiene | `.gitignore` for temp dirs, SQLite, Rust `target/` | `.gitignore` |

## Verification

- Linux, Python 3.12, `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests`: 248 run,
  1 failure, 3 errors, 9 skipped. The same four tests fail on the original tree on this sandbox. See
  CHANGELOG v5 for their names.
- Rust: not compiled (no cargo on the verification machine). The policy patterns were checked by hand
  and by a script for unsupported syntax, but `cargo test` has not run.

## Not verified

- **Windows.** Nothing in v5 has run on Windows. Run the release checklist below first.
- **CMD and PowerShell** against real shells, including the new blocks.
- **Junctions and reparse points** in the path checks (realpath behaviour on NTFS).
- **Trash-name collisions** and purge-time mtime checks.
- **Rust** compile, `cargo test`, and clippy with `-D warnings`.
- **Redaction** remains pattern-based and is not a guarantee.

## Next steps, in priority order

1. Windows run of the checklist below.
2. Purge mtime checks are in place (v4); trash-name collisions and long names are fixed in 0.6.15. Re-verify on Windows.
3. Watcher debounce and self-event suppression (`daemon/watcher.py`).
4. FTS5 index to replace the 10,000-chunk BM25 cap (`retrieval/hybrid_engine.py`).
5. DPI pass at 100%, 150%, 200%.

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
