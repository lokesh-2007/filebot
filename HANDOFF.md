# FileBot: Handoff for the Next Development Stage

**Repo:** `filebot` (HEAD `b888a37 Stop approved commands and kill their whole process tree`, branch `main`)
**Owner:** Lokesh (github.com/lokesh-2007/filebot)
**Status date:** 2026-12-02

## 1. Current state at a glance

| Check | Result |
|---|---|
| `python -m unittest discover -s tests` (QT_QPA_PLATFORM=offscreen) | 202 run, **4 failures, 7 errors, 3 skipped** |
| Git | clean except this HANDOFF.md |
| Core features | implemented (see section 2); several are regressing per the test failures below |

The project is feature-rich but **not green**. Fix the failing tests before adding features.

## 2. What FileBot is

A local, Windows-first desktop assistant. A PyQt6 corner avatar opens a popover chat. It can:

- search and summarize indexed local files (BM25 + filename + optional dense search, fused with RRF),
- open, read, and list files and folders inside configured roots,
- create, delete (to a recoverable trash), move, and rename files, always after explicit confirmation,
- stage CMD and PowerShell commands for approval, with a policy engine that blocks dangerous or chained commands,
- answer open-ended questions through a local Ollama model driven by nanobot tools, with streaming.

Safety model: nothing mutating runs without an explicit approval recorded in SQLite. The model can only propose.

## 3. Architecture

| Area | Files |
|---|---|
| Entry points | `app.pyw` (GUI), `filebot_config.py`, `filebot_version.py` |
| Chat runtime | `agent/bot_runtime.py` (routing, `ask`, `ask_streaming`, model lifecycle, approvals) |
| Intent router | `agent/fast_router.py` (regex router, runs before any LLM call) |
| Tools | `agent/tools/file_ops_tool.py`, search, read, list, create, `propose_cmd`, `propose_powershell` |
| Policy and exec | `executor/` (CMD and PowerShell policy, process runner with timeout and tree kill) |
| Retrieval | `retrieval/` (parsers, hybrid engine, dense index, watcher queue) |
| Lifecycle | `daemon/`, `ui/` (avatar and popover), `storage/` (SQLite schema and claims) |
| Config | `config/settings.yaml`, `config/cmd_policy.yaml` |
| Tests | `tests/` (test_core, test_file_ops, test_lifecycle, test_config, and others) |

## 4. Failing tests (must fix first)

**Errors (7):**
- `test_core.DatabaseTests.test_open_downloads_folder_is_direct_and_skips_model_context`
- `test_core.DatabaseTests.test_open_natural_folder_names_directly_inside_configured_roots`
- `test_core.PolicyAndParserTests.test_read_only_windows_utility_uses_system32_working_directory`
- `test_file_ops.FileOpsTests.test_fuzzy_folder_resolution_reports_ambiguity_without_opening`
- `test_file_ops.FileOpsTests.test_open_and_list_directory_match_spaced_names_at_bounded_depth`
- `test_file_ops.FileOpsTests.test_open_directory_resolves_named_child_inside_configured_root`
- `test_lifecycle.LifecycleTests.test_result_activation_opens_indexed_file_and_records_feedback`

**Failures (4):**
- `test_config.ConfigTests.test_shipped_settings_load_and_expand_environment_path`
- `test_core.DatabaseTests.test_command_claim_is_single_use`
- `test_core.DatabaseTests.test_command_timeout_kills_process_and_records_timeout`
- `test_lifecycle.LifecycleTests.test_command_approval_and_rejection_flow_through_real_audit_rows`

**Likely cause:** most errors involve opening or listing folders and Windows paths (System32, spaced names, env-var expansion). Several tests assume Windows APIs such as `os.startfile` and `cmd /c`, which are not available on the Linux test machine. Run the suite on Windows before concluding these are real code bugs. Mark platform-only tests with `skipUnless(os.name == "nt")` if that is the cause.

Get the exact traceback with:
`python -m unittest <dotted.name> 2>&1 | less`

## 5. Routing gaps observed (fast_router)

Probed in a session with the current router. Natural phrasing that falls through to the slow model (`chat`) or to the wrong intent:

- `hi`, `hello filebot`, `thanks!`, `what can you do?`: small talk goes to the model. Add a greeting/help intent.
- `move report.docx to Documents`, `move report.docx to the Reports folder`, `copy notes.txt to Backup`, `rename old.txt to new.txt`, `rename the file old.txt as new.txt`: all fall through to `chat`. Move, copy, and rename need the natural "X to Y" form.
- `make a folder called Reports`, `create folder Projects`, `new folder named Archive`: fall through. Folder creation needs a pattern.
- `yes`, `no`, `cancel`: fall through when a proposal is pending. These must map to approve/reject of the latest pending proposal.
- `undo`: not supported. Should restore the most recent trashed file.
- `show me the biggest files in Downloads`, `how many files are in Documents`, `show my ip address`, `where am i`, `pwd`, `show disk space`: not handled.
- `help` routes to `cmd` (the CMD-help rule matches the bare word). Fix so `help` means FileBot help.
- `list running processes` routes to `list` folder instead of a process listing.
- `read the first one` and `summarize the second result`: numbered result references are not resolved against the last search.

Add a test per phrase when fixing these.

## 6. Suggested plan for the next stage

1. **Make the suite green** (section 4). Add `skipUnless` markers for Windows-only tests so Linux CI passes, and run the rest on Windows.
2. **Close the routing gaps** (section 5). Use table-driven tests: a list of (phrase, expected intent) pairs.
3. **Pending-approval UX:** `yes` / `no` / `undo` should work in both the GUI and the terminal. Confirm the avatar shows the alert state when a proposal is waiting.
4. **Numbered result references:** keep the last search results in the session and resolve "open 2", "read the first one", and "rate 1 up" against them.
5. **Responsive popover:** layout should adapt to the popover size and to high-DPI screens. Test with `QT_QPA_PLATFORM=offscreen` and at 100%, 150%, and 200% scaling.
6. **Packaging:** PyInstaller spec for a single-folder build and a login-autostart option (Task Scheduler or Startup folder).
7. **Dependencies:** `pynput` (global hotkey) and `fastembed` are not installed in the test environment. Mark those tests as skipped when the package is missing, and document it in the README.

## 7. Environment notes

- Python 3.12 on Linux for tests. Target runtime is Windows 10/11.
- Install: `pip install -r requirements.txt` (PyQt6, PyYAML, watchdog, bm25s, PyMuPDF, python-docx, nanobot-ai, ollama). Optional: pynput, fastembed, chromadb.
- The local model is Ollama, default `qwen2.5-coder:3b`. Model unloading is handled by `keep_alive: 0` on sleep.
- Do not commit `storage/data/`, `.filebot_trash/`, or model files.

## 8. Definition of done for the next stage

- `unittest discover` is green on Windows, with platform skips documented.
- Every phrase in section 5 has a passing test and routes to the intended intent.
- Approval flow works end to end from both the GUI and the terminal.
- Packaged build runs on a clean Windows machine without Python installed.
