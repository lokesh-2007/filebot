# Changelog

## Immediate queued filename search 0.6.22

- On a single-term search miss, index up to three already queued files whose
  filenames match the term, then retry search. Other queued files remain for
  background indexing. This helps files created moments before a search.
- Show elapsed local-model progress for summaries and drafted content.
- Answer `powershell help` locally so it cannot stall on a model request.
- Search can still wait for large matching files, and cold model generation
  remains hardware dependent; the UI can cancel it.

## Feedback, fresh reads, and chat budget 0.6.21

- Pass the selected file path when refreshing search feedback; votes now update
  live ranking without the missing-argument error.
- Allow bounded exact-file reads inside configured roots before background
  indexing finishes, using the existing safe direct parser.
- Reduce the general-chat tool list and retrieved context budget to fit the
  small local model more reliably.
- Change the default hotkey to Ctrl+Alt+F12 to avoid the observed collision.
- Targeted regression run: 122 tests passed. Search discovery still depends on
  indexing; local generated summaries remain subject to CPU model latency.

## Resolved Python installer execution 0.6.20

- Execute approved Python package proposals with the base interpreter's
  absolute path and argument list, avoiding CMD and PATH resolution.
- Fail with an audited error if the interpreter is unavailable.
- Focused package and runner tests passed (18 tests, 15 platform skips).

## Social chat and installer execution 0.6.19

- Social-only turns use an empty tool registry to reduce prompt overhead.
- Approved binary Python installs have a bounded five-minute timeout; ordinary
  commands retain their configured timeout and cancellation remains available.
- Share the exact installer command recognizer between policy and execution.
- Focused validation: 103 tests passed with 15 platform-specific skips. No
  packages were installed and no new live inference latency is claimed.

## Task-based CMD proposals 0.6.18

- Translate named Python library installs and common system-information tasks
  directly into approval proposals, avoiding model latency for these requests.
- Add an explicit configurable binary-only, current-user Python installation
  exception. Arbitrary pip commands remain blocked; no installs were executed
  during development. Rust installer parity remains open.
- Add regression checks for task translation and shell-syntax rejection.

## Chat request efficiency 0.6.17

- Social-only greetings and acknowledgements skip document retrieval to avoid
  waiting behind indexing; substantive questions retain grounded file context.
- Close unstarted model coroutines when their event loop is unavailable.
- Ignore native desktop build artifacts.
- Validation: full Python suite passed (286 tests, 16 skipped) before the
  coroutine cleanup; all 15 chat-context tests passed after that addition.
- Live isolated two-file Ollama benchmark: first text 42.46 seconds cold and
  4.79 seconds warm. These are machine-specific measurements, not an SLA;
  idle model unload was not confirmed and full release acceptance remains open.


## Search candidate reliability 0.6.16

- Ignore stale and empty-path candidates during rank fusion, and count each
  chunk only once per retrieval source so duplicates cannot inflate relevance.
- Return no results for nonpositive fusion limits.
- Verification: all 26 retrieval tests passed on local Python 3.13; this is
  focused coverage, not supported-version or live-model release acceptance.

## Command safety, file-name and redaction hardening 0.6.15 — 2026-12-18

- **Command policy hardening.** `config/cmd_policy.yaml` now blocks living-off-the-land and mass-delete
  commands by their first word: `robocopy`, `xcopy`, `forfiles`, `certutil`, `bitsadmin`, `mshta`,
  `rundll32`, `regsvr32`, `wscript`, `cscript`, `curl`, `wget`, `wmic`, `cmd`, `start`, `call`, `ftp`,
  `telnet`, `nc`, `netsh`, `at`, `vssadmin`, `fsutil`, `attrib`. Anchoring to the first word keeps
  filenames such as `my start.txt` usable.
- **Rust-compatible policy patterns.** Lookahead was replaced with a consuming `(?:\s|$)`. The Rust
  loader uses the `regex` crate, which rejects lookaround, so the earlier draft would have broken the
  Rust policy at load time. A test now forbids lookaround and backreferences in the policy file.
- **Windows-safe file names (`agent/tools/path_rules.py`).** New and existing folder or file names are
  refused when they are Windows reserved device names (with or without an extension), contain
  `< > : " / \ | ? *` or control characters (this also blocks alternate-stream syntax), end in a dot or
  space, or exceed 255 characters.
- **Trash names stay within the limit.** Moving a long file to `.filebot_trash` no longer fails when the
  timestamp prefix pushes the name past 255 characters: the stem is shortened and the extension kept. A
  free name is checked before the move, so an existing trash entry is never overwritten.
- **Secret redaction.** Added Google API keys, Slack tokens, JSON Web Tokens, and passwords inside
  connection URLs (the username is kept).
- **Shared policy fixtures.** `tests/fixtures/policy_cases.json` holds CMD, PowerShell, filename, and
  control-character cases for a Python test and a future Rust conformance test.
- **Test hygiene.** `.gitignore` excludes `tests/tmp*/`, SQLite state, and Rust `target/`. Those temp
  directories are left behind only when a test run is killed before cleanup.
- **Known failures carried over (not regressions).** `test_command_runner.StopButtonTests` (Qt setup),
  `test_file_flows...test_bare_yes_with_nothing_pending_is_not_an_action`, `test_lifecycle` (imports
  `app.pyw`, which needs `nanobot`), and `test_startup...heavy_model_stack`. The original tree shows the
  same four on the sandbox used for this release. Verify on Windows.
- **Tests.** Python suite on Linux: 248 run, 1 failure and 3 errors (all listed above), 9 skipped. The
  original tree on the same sandbox: 223 run, the same 4 failing. Rust was not compiled (no cargo here).

## v4

- **Empty the trash, with approval.** `empty trash` / `purge trash` never deletes on the first message.
  It counts the items in every configured root's `.filebot_trash`, states how many items and megabytes
  will be removed permanently and that this cannot be undone, and stages a one-time `CONFIRM <code>`.
  Confirmation removes only the top-level entries of those trash folders, and only if the trash still
  matches the snapshot taken when the purge was staged (names, sizes, modification times). Anything added
  or changed since then is refused and nothing is removed. Symlinks inside the trash are unlinked, never
  followed. A purge is recorded in `trash_purge_audit` and is excluded from `undo`.
- **List the trash (read-only).** `show trash` / `what is in trash` lists the items and their sizes without
  changing anything.
- **Routing fix.** The broad delete rule matched "trash" anywhere in a sentence, so "empty trash" would
  have staged a single-file delete. The purge and list rules now run before it; `trash old.txt` still
  stages a delete.
- **Approval words cover purges.** A bare `yes` answers a single pending purge; with several pending
  changes it refuses to guess, as before.
- **Tests.** Suite: 258 run, OK, 10 skipped on Linux (was 245). New: `tests/test_trash_purge.py` (13 tests),
  including mutation-checked guards for the manifest comparison, the trash-only scope, and the confirmation gate.

## v3


- **Recoverable deletes moved to `.filebot_trash`.** Confirmed deletes move the unchanged file into
  `<root>\.filebot_trash` instead of calling the Windows Recycle Bin shell API. The shell call (and its
  `FOF_NOCONFIRMATION` suppression of the permanent-delete warning) is removed, so there is no
  Windows-only delete path left to verify. Trash folders are excluded from indexing and search.
- **Staged move, copy, rename and create-folder.** Natural phrasings ("move report.docx to Documents",
  "copy notes.txt into Backup", "rename old.txt to new.txt", "create folder Reports") create an audited
  `file_op_audit` row with a one-time code. Nothing changes until `CONFIRM <code>` (or a bare `yes` when
  exactly one change is pending). The source's size and mtime and the destination's absence are re-checked
  at execution time; destinations must be inside configured roots and are never overwritten.
- **Undo.** `undo` reverses the most recent un-undone change: restores a deleted file from the trash, moves
  a moved or renamed file back, moves a copy into the trash, or removes an empty folder it created. Each
  refusal (name reused, folder not empty, original missing) changes nothing.
- **Numbered results.** After a search or an ambiguous-name list, `open 2`, `read number 3`,
  `delete the first one`, `summarize 2` act on that item. Out-of-range numbers change nothing.
- **Typed codes and approval words.** `CONFIRM <code>` / `CANCEL <code>` work for both deletes and file
  operations. A bare `yes` / `no` answers a single pending file change and refuses to guess when several
  are waiting; command approvals stay with their approval card.
- **Output redaction.** `executor/redact.py` removes common secret shapes (password/token/api-key
  assignments, bearer and authorization headers, PEM private-key blocks, AWS/GitHub/OpenAI-style tokens)
  from command output before it is stored in `cmd_audit` or shown in chat. Best-effort, not a guarantee.
- **Routing.** New deterministic rules (`FastRouter.file_op_parts`, `ordinal_action`, `typed_code`,
  `is_undo_request`) run before the delete and create rules. Prose such as "copy of my resume, where is it"
  still routes to search, and "move a.txt b.txt" still routes to the CMD proposal path.
- **Scripts.** `setup.ps1` checks the required prefetch scripts, accepts `-RunTests` to run the full
  suite, and reminds about `.filebot_trash` and `undo`. `start.ps1` exits with a message instead of
  starting a second copy when FileBot is already running.
- **Tests.** Suite: 245 run, OK, 10 skipped on Linux (was 213). New: `tests/test_file_flows.py` (32 tests)
  covering routing, the staged flows, undo, approval words, numbered results, redaction, and the
  mutation-checked safety guards.

## Unreleased (next)

- Typed approvals: a bare `yes` / `no` (and `ok`, `sure`, `cancel`, ...) now decides the single pending
  CMD/PowerShell proposal through the same `PopoverCard._decide` path as the Approve/Reject buttons.
  The decision words come from `FastRouter.approval_decision`, which only matches whole-message
  approval words, so prose such as "yes, but first find my notes" is never treated as approval. If more
  than one command is pending, nothing is decided and the user is asked to click the one they mean.
  Covered by `ApprovalWordRoutingTests` and `TextApprovalTests`.
- Suite: 213 run, OK, 10 skipped on Linux (two consecutive runs).


## Unreleased

- Bare `help` (or `?`) now shows FileBot help instead of staging a CMD `help` command for approval.
  "list running processes" / "what's running" stage `tasklist` for approval instead of listing a folder.
  Both are routed by `FastRouter` and handled in `ask` and `ask_streaming`; covered by
  `BareHelpAndProcessRoutingTests`.
- Test suite fixes for non-Windows runners: Windows-only tests (Explorer folder open, `%SystemRoot%`
  System32 behaviour, `%VAR%` syntax) are marked `skipUnless(os.name == "nt")`; command-runner tests
  use a fake `SystemRoot` with stand-in shells; the timeout test's fake process mirrors the runner's
  polling loop and uses a pid that cannot name a real process group. Linux result: 206 run, OK, 10 skipped.

- Let the user stop an approved CMD/PowerShell command: `CommandRunner.cancel()` and the existing
  Stop button now end the running command. Timeouts and cancellation terminate the whole process
  tree (`taskkill /T /F` on Windows, process group elsewhere) instead of only `cmd.exe`, which left
  children such as `ping -t` running and holding the output pipes. Cancelled commands are audited
  as failed with exit code 130.
- Add `tests/test_command_runner.py` (results, single-use claim, unapproved rows, policy and risk
  rechecks, fail-closed policy/shell/cwd, timeout, cancel, Stop button). It runs the real runner
  against POSIX `cmd.exe`/`powershell.exe` shims, so it verifies runner logic on Linux only, not
  Windows CMD behaviour; the process-tree kill on Windows (`taskkill`) is unverified.

- Fix chat routing that mistook ordinary requests for commands: un-prefixed CMD input now
  needs command-shaped arguments, so "where is my budget file" and "help me find…" are
  searches or conversation instead of staged `where`/`help` proposals. `echo`, `set`, `path`,
  `prompt`, `assoc`, and `ftype` require the `cmd:` prefix.
- Fix a delete-safety routing bug: typo correction rewrote `move` to `remove`, so "move
  report.docx to Documents" produced a delete confirmation. Valid command words are never
  rewritten and destructive verbs are only restored from one-keystroke, same-first-letter slips.
- Stage `run command whoami` as `whoami` (not `command whoami`) and let multi-line `cmd:`
  input reach the policy so it is refused with a clear "Blocked" message instead of falling
  through to the model.
- Repair two stale `test_core` model-path tests and add `tests/test_command_routing.py`
  (prose false positives, command shapes, typos, move-vs-delete, blocked staging).
  Verified on Linux only (Python 3.12, offscreen Qt); Windows execution is not covered here.

- Align Rust memory-sensitive context, output, embedding, and indexing batch
  validation with the supported Python profile; use eight as the bounded
  fallback embedding batch in both implementations.
- Treat SQL wildcard characters in SQLite fallback queries literally, while
  preserving exact filename ranking; refresh the 10k/100k timing baseline.
- Wire Rust Stop cancellation through Ollama readiness polling, with cleanup
  limited to the server child FileBot started.
- Add a native Rust vocabulary editor backed by the persisted SQLite glossary.
- Append Rust streamed chat output in place and trim the bounded transcript only
  after it crosses the retention threshold, preserving UTF-16 characters.
- Make the missing-BM25 fallback regression test explicitly simulate the
  unavailable dependency instead of relying on the host's installed packages.
- Record current loopback restrictions and the passing OneDrive folder-open
  acceptance case without overstating live model or RAM validation.
- Run all 57 Rust core tests and both native transcript tests by linking against
  the existing local ONNX Runtime DLL through a temporary import library.
- Spell out remaining Rust file-operation and PowerShell parity gates to keep
  the Python support boundary explicit.
- Improve SQLite fallback retrieval for exact filenames and filename-only
  queries by matching query terms in file names and ranking stronger name hits
  ahead of body-only matches. Record the measured 10k/100k latency tradeoff.
- Document the local Rust verification boundary: format/check/clippy pass
  offline, while running linked core tests requires the ONNX Runtime library.
- Add a validated soft memory budget for managed Ollama. After a turn completes,
  FileBot requests model unload at 90% of the configured combined resident
  working-set budget; it does not interrupt the request or stop Ollama, and it
  leaves external Ollama services alone.
- Benchmark the synthetic SQLite lexical fallback at 10,000 and 100,000 chunks
  and record measured p50/p95 times and corpus limitations in the roadmap.
- Bind FileBot-managed Ollama to its configured host and allow the local
  benchmark to use an alternate loopback port when the default is occupied.
- Record Windows benchmark findings: port 11434 is already bound but opaque to
  the session, while loopback connects remain blocked even when Ollama starts
  successfully on 11435; clarify that these runs do not include inference RAM.
- Add a synthetic-corpus benchmark for cold/warm chat, wake/index duration,
  FileBot/Ollama private commit and working set, Ollama model/VRAM estimates,
  and total-system RAM. Add chat stage timings and never save prompt/answer text.
- Set conservative model concurrency and context limits for FileBot-managed
  Ollama, reduce default embedding/index batches, and reject larger memory
  settings that exceed the supported Python profile. Cap the in-memory BM25
  index and retain vector/SQLite search for larger corpora.
- Cache successful Ollama readiness checks briefly to remove a local HTTP
  round-trip from quick follow-up turns, then invalidate after inference errors.
  Show first-token wait feedback sooner and guide the model toward concise,
  natural, result-first responses. Detect invented plain-text calls for every
  registered FileBot tool so the chat never presents them as completed actions.
  If FileBot's Ollama launch exits, it makes one final health check for a
  competing instance and reports the process exit code when the endpoint stays down.
- Add audited, explicit-approval Windows PowerShell proposals for allowlisted
  inspection and basic file/folder commands. Preserve CMD approvals, block
  PowerShell script/chaining/delete commands, and migrate old audit rows as CMD.
- Open configured folders such as Downloads or a named folder inside OneDrive directly from the chat prompt without making a model request or adding retrieval context. Include Downloads in the default watched roots and follow Windows' redirected Documents folder.
- Start each awake model session with a clean transcript and retry once after an old transcript fills the local context, while keeping the visible desktop chat history.

- Open FileBot as a resizable chat window with one prompt composer; move glossary
  editing out of the main chat flow and keep window controls native.
- Route find requests directly to local results; create new text files only
  inside configured roots without overwriting, and require a short-lived token
  before moving an unchanged delete target to Windows Recycle Bin.
- Add bounded, read-only access to indexed file excerpts for conversational
  answers, including direct “read report.txt” requests and model-backed
  summaries of specifically named files. Enforce current index membership and
  configured-root containment. Explicit create requests can create a new UTF-8
  text/source file inside configured roots without overwriting; delete requests
  require a one-time chat code and move the unchanged file to Windows Recycle
  Bin. CMD execution remains behind its separate explicit approval gate.
- Add bounded folder listings for configured roots; skip links that resolve
  outside those roots and keep the list output capped for small model contexts.
- Keep SQLite lexical retrieval available when vector dependencies or queries
  fail, and cap model search results and prompt evidence to protect local model
  context budgets.
- Persist the last 50 local chat turns so the visible transcript stays aligned
  with the assistant session across sleep/wake and app restarts.

## Product setup and shutdown polish 0.6.14 — 2026-11-27

- Add a right-click avatar menu with an explicit Quit FileBot action so users
  can cleanly stop background services before updating the source checkout.
- Document the source-based upgrade steps, persistent data locations, and the
  remaining signed-installer gate. Correct outdated Python version and parser
  coverage claims in the README.
- The avatar menu action is covered by a Qt lifecycle test; installer signing
  and automated installer upgrades remain unimplemented.

## Normalize Rust retrieval signal paths 0.6.13 — 2026-11-27

- Normalize paths when reading ranking signals, matching the canonical path
  handling used when recording opens and votes.
- Split Rust coverage so open and vote contributions are checked independently.
- Windows CI exposed this parity edge case; the local Rust test binary still
  cannot link because ONNX Runtime binaries are unavailable in this environment.

## Windows desktop acceptance coverage 0.6.12 — 2026-11-27

- Add Qt integration flows for avatar and hotkey-bridge wake, selected-file
  opening and feedback persistence, real audit-row approval/rejection, and
  idle resource unload. Existing tests cover streamed text and cancellation.
- Correct BM25S result tuple handling and ignore zero-score rows, preventing
  unrelated files from appearing as lexical matches.
- The six targeted Qt acceptance tests pass locally. The full suite stalls when
  Python's Windows asyncio proactor attempts to create a loopback socket pair
  in the managed sandbox; Windows CI remains the full-suite gate. Tests use a
  local process stub for approved CMD and do not claim live Ollama or physical
  keyboard injection.

## Rust on-demand Ollama recovery 0.6.11 — 2026-11-27

- Match the Python settings for local Ollama auto-start and bounded startup
  waiting. Rust now finds the standard Windows install or PATH entry, starts
  `ollama serve` without a console on first model use, and reports early exit,
  missing executable, timeout, or missing model clearly.
- Recheck and restart a server process FileBot launched if it later exits.
- Verify Rust formatting, clippy, and core/desktop type checking. Live Ollama
  startup and Rust test execution remain unverified in this network-restricted
  environment because ONNX Runtime is unavailable for linking.

## Rust retrieval signal parity 0.6.10 — 2026-11-27

- Wire the Rust settings glossary into one-time SQLite seeding and query
  expansion; support transactional glossary edits in the core database.
- Record successful indexed-file opens and Helpful/Not helpful votes in the
  shared signal table, and apply bounded signals to native search ranking.
- Add native desktop feedback buttons for the selected result.
- Refresh only the selected file's cached ranking counters after a Python UI
  open or vote, avoiding a full-corpus BM25 rebuild on the GUI thread.
- Verify formatting, clippy, and Rust core/desktop type checking. Rust test
  binaries could not link here because the ONNX Runtime download is unavailable;
  Windows execution and live model behavior remain unverified.

## Retrieval relevance checks 0.6.9 — 2026-11-27

- Add an offline SQLite corpus regression for an edited glossary alias and
  competing retrieval results with open/feedback signals.
- Refresh cached lexical rows immediately after Helpful/Not helpful feedback so
  the persisted vote affects subsequent searches in the same awake session.
- The fixture validates lexical behavior only; semantic relevance against a
  representative personal corpus and real embeddings remains unmeasured.

## Bounded and cancellable chat requests 0.6.8 — 2026-11-27

- Make Stop cancel Ollama preflight and server-start waiting as well as an
  active Nanobot turn.
- Add a configurable 15–600 second request deadline (180 seconds by default);
  timed-out turns are cancelled and return a clear recovery message.
- Shorten the local Ollama model-list probe timeout and clarify elapsed-wait UI
  feedback so chat does not appear idle or wait forever.
- Verify timeout configuration, preflight cancellation, coroutine cancellation,
  and popover Stop behavior with focused tests.

## Responsive local assistant improvements 0.6.7 — 2026-11-25

- Add an in-app glossary editor with add/remove controls and transactional
  SQLite replacement; user edits remain authoritative across restarts.
- Seed configured aliases once, so deleted aliases are not restored at wake.
- Correct Tree-sitter integration to use the pinned package's offline registry
  check and bounded processing API; fix the C# grammar's canonical name.
- Add a Stop control that cancels an active streamed/model request without
  blocking the popover; hide it for local-only search turns.
- Log request duration and time-to-first-token in the rotating local log without
  recording prompts, snippets, or model output.
- Log wake initialization time and Windows working-set snapshots after dormant
  startup, wake, and idle unload to support on-device tuning.
- Verify glossary persistence, source chunk metadata, offline parser fallback,
  and background indexing priority with focused tests.

## Source indexing and queue priority 0.6.6 — 2026-11-25

- Add bounded Tree-sitter syntax-aware chunks for common source/config languages,
  including line ranges and symbol headings. Cache grammars during setup; at
  runtime, check local parser availability first and never download on wake.
- Add the configured code extensions and parser deadline, with bounded text
  fallback when a selected grammar is not cached or parsing fails.
- Run the indexing worker in Windows background CPU and I/O priority mode and
  restore normal priority when the worker exits.
- Verify parser bounds, offline fallback, background-priority cleanup, and the
  existing watcher/index retry behavior with focused tests.

## Faster wake feedback 0.6.5 — 2026-11-25

- Show the popover immediately while retrieval resources initialize in the
  background, then attach search/chat services to the same card when ready.
- Gate requests during startup with a clear loading message and dismiss the
  loading card cleanly on cancel or initialization failure.
- Verify the behavior with the full Qt lifecycle test suite.

## Responsiveness and on-demand chat 0.10.2 / 0.6.4 — 2026-11-25

- Route obvious file searches in Ask directly to the local index. This avoids
  Ollama startup and agent overhead for a request the index can already answer.
- Open explicitly named indexed files directly through the safe root/index
  checks, avoid the model for that common action, and show choices for duplicate
  basenames. Persist successful opens and Helpful/Not helpful feedback as bounded
  retrieval ranking signals.
- Expand configured personal shorthand through SQLite's glossary table before
  retrieval while preserving exact-token matching and hybrid relevance.
- Keep queue draining in the background index worker instead of synchronously
  processing up to 100 files before returning search results.
- Start the Windows Ollama server on the first model-backed request when enabled
  in settings, then report a bounded startup timeout or a missing model clearly.
- Fix frameless avatar clicks and add a root-checked open action for Rust search
  results. Search remains available without loading the language model.
- Focused Python runtime/config checks pass; Rust formatting, check, and Clippy
  pass. Full local Python discovery remains subject to the managed Windows
  loopback socket restriction; CI runs the supported Python 3.11/3.12 matrix.

## Rust desktop responsiveness 0.10.1 — 2026-11-25

- Run local SQLite search on a background thread so index size does not block
  avatar and popover input.
- Display the current lifecycle state and Windows working-set memory in the
  popover status row; keep per-turn latency metrics visible after streaming.
- Start the bounded dirty-queue index worker so changed files become searchable
  without activating the ONNX embedding model.
- Verified with offline Rust core and desktop type-checks, formatting, and
  warning-free Clippy. Windows CI verifies tests and the native desktop crate.

## Rust migration desktop preview 0.10.0 — 2026-11-25

- Add a separate, low-overhead Win32 desktop shell with a draggable corner
  avatar, configurable hotkey, popover search/chat UI, streamed output,
  cancellation, and explicit command approval/rejection controls. Start the
  bounded SQLite dirty-queue index worker so newly watched files become
  searchable without loading the embedding model.
- Keep chat/runtime calls off the UI thread, cap pending UI events and visible
  transcript memory, run SQLite search away from the window thread, and poll
  command state at a bounded interval.
- Show first-token, Ollama preflight, and total turn timings in the popover to
  make latency tuning observable without logging prompt or response text.
- Add a Windows CI type-check and clippy gate for the desktop crate. Offline
  `cargo check` and warning-free clippy pass; live Windows UI and working-set
  measurements remain outstanding.

Version numbers follow semantic versioning. This project is pre-1.0; minor
versions may still change behavior while the Windows release is stabilized.

## Rust migration core 0.1.0 — 2026-11-25

- Add a separately tested Rust core for typed settings, WAL SQLite persistence,
  durable dirty-queue retries, command audit transitions, and the default-deny
  CMD policy. The crate is not yet the desktop app; Python 0.6.3 remains the
  supported Windows executable until Rust reaches feature parity.
- Add Windows CI formatting, clippy, and Rust unit-test gates. The 15 core tests,
  formatting check, and warning-free clippy run pass locally.

## Rust migration core 0.2.0 — 2026-11-25

- Port the low-memory recursive watcher, initial scan, root/extension/exclusion
  checks, debounce, and directory rename/delete queueing to Rust.
- Add the proposal-only CMD tool, deterministic intent router, and approved
  command runner with live policy rechecks, a sanitized System32 search path,
  bounded output, timeout, and durable audit completion.
- Add bounded TXT/Markdown parsing and transactional SQLite file/chunk
  replacement, deletion, and lexical search.
- Verified with 29 Rust tests, formatting, and warning-free clippy.

## Rust migration core 0.3.0 — 2026-11-25

- Add native PDF and DOCX extraction with page/heading metadata and bounded
  output/ZIP expansion, plus a durable index queue worker with SHA-256 revisions,
  configured-root checks, retry backoff, and worker shutdown.
- Replace substring matching with maintained FTS5 lexical ranking; existing
  SQLite chunks are backfilled into the FTS index on initialization.
- Normalize Windows extended-length paths and match file operations
  case-insensitively so watcher events and canonical paths refer to one record.
- Verified with 34 Rust tests, formatting, and warning-free clippy.

## Rust migration core 0.4.0 — 2026-11-25

- Add a dormant fastembed ONNX engine using BGE-small, persisted float32 vectors,
  bounded incremental embedding, cosine search, and RRF fusion with SQLite FTS5.
- ONNX and model weights initialize only after explicit activation; the engine
  keeps FTS5 search available when semantic inference is inactive or unavailable.
- Verify Rust 1.92 MSRV and lockfile usage in Windows CI. Verified with 37 Rust
  tests, formatting, and warning-free clippy.

## Rust migration core 0.5.0 — 2026-11-25

- Add a lazy local Ollama chat runtime with bounded conversation history,
  configured keep-alive unload, and model preflight checks.
- Restrict each routed turn to one tool surface: search, indexed/root-contained
  file open, or proposal-only CMD. No shell tool is exposed to model output.
- Support Qwen text-encoded function calls, cap tool turns/calls, bound HTTP
  response bodies, and reject non-loopback Ollama endpoints.
- Verified with 43 Rust tests, locked dependencies, formatting, and warning-free
  clippy. The native UI and lifecycle wiring remain in progress.

## Rust migration core 0.6.0 — 2026-11-25

- Stream ordinary local chat text as Ollama emits it and let the UI cancel the
  active read. A cancelled answer is not appended to conversation history.
- Keep action-intent turns buffered so model-generated tool-call sketches are
  validated before an action result is presented as assistant prose.
- Preserve the 2 MiB response cap and report stream read failures explicitly.
- Verified with 45 Rust tests, locked dependencies, formatting, and warning-free
  clippy. Live Ollama and Windows UI checks remain outstanding.

## Rust migration core 0.7.0 — 2026-11-25

- Add a dormant lifecycle supervisor with explicit wake/sleep, streamed turns,
  automatic idle unload, and avatar-ready `sleep`/`active` states.
- Stop its lightweight worker cleanly on drop and surface worker startup errors
  instead of panicking. Supervisor startup does not load Ollama or ONNX models.
- Verified with 47 Rust tests, locked dependencies, formatting, and warning-free
  clippy. Native UI wiring and live Ollama checks remain outstanding.

## Rust migration core 0.8.0 — 2026-11-25

- Bound the always-on watcher channel to 2048 events and its debounce map to
  4096 paths. Saturation persists events through the SQLite dirty queue instead
  of allowing an unbounded in-memory backlog.
- Add configurable Ollama context and response-token limits (4096/256 defaults)
  and reduce embedding batches from 64 to 16 for lower transient RAM use.
- Keep the model warm for 2 minutes between active turns by default, then send
  an immediate unload request at lifecycle sleep to avoid retaining model RAM.
- Verified with 50 Rust tests, locked dependencies, formatting, and warning-free
  clippy. Measure real Windows latency/RAM and resolve the CI check before
  calling these defaults validated.

## Rust migration core 0.8.1 — 2026-11-25

- Canonicalize existing files and parent directories before forming SQLite path
  keys, resolving Windows short-name aliases so indexing, updates, and deletes
  address one record.
- Correct Windows path assertions and retain a saturation-path regression test.
- Verified with 50 Rust tests, formatting, and warning-free clippy on Windows.

## Rust migration core 0.9.0 — 2026-11-25

- Expose per-turn preflight, first-token, total elapsed time, and response-size
  metrics to the future UI without retaining or logging prompt text.
- Resolve Windows short-name aliases even for missing nested paths by
  canonicalizing the nearest existing ancestor before building the SQLite key.
- Keep cancellation and timing instrumentation in the same streaming path so
  response latency can be measured from real use rather than guessed.
- Verified with 50 Rust tests, formatting, and warning-free clippy. Product UI
  integration and on-device latency/RAM benchmarks remain next.

## 0.6.3 — 2026-11-25

- Recheck the local Ollama endpoint and configured model before every chat turn,
  so a stopped service or removed model during an active session gets clear
  recovery guidance instead of a raw connection failure.
- Add regression coverage for reused chat sessions.

## 0.6.2 — 2026-11-25

- Pin the verified Nanobot SDK and Ollama provider versions so upstream API
  changes cannot silently break chat or streamed tool calls on fresh installs.

## 0.6.1 — 2026-11-25

- Check the configured local Ollama endpoint and model before loading the agent.
  Show a direct recovery step when Ollama is stopped or the model has not been
  pulled.
- Document the chat setup recovery steps and add preflight regression coverage.
- Confirmed the preflight reaches the local Ollama server and finds the configured
  `qwen2.5-coder:3b` model on this machine.

## 0.6.0 — 2026-11-25

- Extend the 0.5 production hardening with bounded document parsing, path-root
  enforcement, durable indexing retries, and file-revision consistency checks.
- Stream model text into the popover and scope agent tools to the detected
  intent. Ordinary chat receives no tools; search, open, and command requests
  receive only their matching local tool.
- Add the architecture and safety guide in `AGENT.md`.
- Verified with 64 unit tests plus compile and dependency checks. A live local
  chat returned `CHAT_STREAM_OK`, streamed its first text after about 33 seconds,
  and did not make an unnecessary file search call. A CMD model turn staged
  `whoami` as pending without entering the command runner.

## 0.5.0 — 2026-11-25

- Added lazy model loading, bounded embedding memory, command output limits,
  single-instance guarding, database resource cleanup, and Windows setup scripts.
- Added Windows CI coverage for production dependencies and Python 3.11/3.12.
- This remains a source release without a signed installer.

## 0.1.4 — 2026-11-25

- Stream local model text into the popover as it arrives.
- Limit each agent turn to tools appropriate for its intent: no tools for
  ordinary chat, file search for search requests, file opening for open
  requests, and command proposals for CMD requests.
- A live local-model chat returned `CHAT_STREAM_OK` and began streaming text
  after about 33 seconds on this machine, without making an unnecessary file
  search call.
- A live CMD request staged `whoami` as a pending read-only proposal; the model
  path did not invoke the command runner. Verified with 64 unit tests plus
  compile, dependency, and diff checks.

## 0.1.3 — 2026-11-25

- Make search results explain how to open a match or ask the local model about
  the indexed files.
- Keep the chat panel visibly updated with elapsed wait time while Ollama
  loads or generates a response.
- Verified the real Nanobot/Ollama chat path with the configured local model;
  a cold first response completed in about 34 seconds. All 61 unit tests pass,
  along with compile, dependency, and diff checks.

## 0.1.2 — 2026-11-25

- Keep each indexed file's content hash, metadata, and parsed chunks tied to the
  same filesystem revision. If a file changes during indexing, leave it queued
  for a fresh pass instead of storing mismatched search content.
- Added a regression test that changes a file while parsing and verifies that
  only the new revision is indexed on the next pass.
- Verified with 60 unit tests plus compile, dependency, and diff checks.

## 0.1.1 — 2026-11-25

- Bound extracted text and DOCX archive expansion to protect memory during
  indexing of large or highly-compressed files.
- Hash files in 1 MB blocks instead of reading each complete file into memory.
- Verified with 59 unit tests plus compile, dependency, and workflow checks.

## 0.1.0 — 2026-11-25

- Delivered the Windows avatar, hotkey, popover, local indexing, hybrid search,
  Ollama chat, and approval-gated CMD workflow.
- Added root-scoped indexing and file opening, exact short-token search, and a
  Nanobot streaming tool-call adapter for Qwen's text-form tool responses.
- Added SQLite retry backoff and legacy queue migration, plus safe recovery of
  command audit rows after an unclean shutdown.
- Added Windows setup and launch scripts, privacy/operations documentation, and
  CI coverage for Python 3.11 and 3.12.
- Verified the current tree with 57 unit tests, compile checks, dependency checks,
  and a live local Ollama tool-call check.

This version is a source release. It does not include a signed installer.
