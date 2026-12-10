# Open Bot Police repository instructions

Open Bot Police (whose internal Python package and module namespace are `sensor`) is a desktop app that watches local Claude Code and Codex sessions and reviews them with a second model. It reads transcripts and never changes them. It sends a prompt into a session only when the user says so (Send, Fix all), and Steering, off by default, hands new issues to Claude Code through its own hooks.

Read [docs/architecture.md](docs/architecture.md) first: the parts, how a transcript line becomes an issue, and where each piece of code is. [docs/agent-adapters.md](docs/agent-adapters.md) covers the coding agents.

## Commands

| Task | Command |
|---|---|
| Install | `npm run setup` |
| Check a change (what CI runs) | `npm run check` |
| Format and fix lint | `npm --prefix frontend run format`, and in `backend/`: `uv run --no-sync ruff format src tests ../scripts`, `uv run --no-sync ruff check --fix src tests ../scripts` |
| The app in a browser with no account | `npm run dev:fixture` |
| The app in a browser on your real sessions | `npm run dev` |
| The desktop app | `npm run desktop:dev` (the real data folder unless `SENSOR_DEV_DATA_DIR` is set), `npm run desktop:build` |
| One backend test | `cd backend && uv run --no-sync pytest tests/test_x.py -k name` |
| One interface test | `npm --prefix frontend test -- src/sensor/x.test.tsx` |
| The Rust shell | in `src-tauri/`: `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` |
| After changing a route's response | `npm run generate:api`, and commit `backend/openapi.json` and `frontend/src/lib/api.gen.ts` |
| A prompt change against a real model | `scripts/verify-sensor-live.py` (synthetic cases; see CONTRIBUTING) |
| A release | `node scripts/version.mjs 0.2.0`, then [docs/RELEASING.md](docs/RELEASING.md) |

## Rules

- **Providers are like agents.** Each model provider is a class in `backend/src/sensor/providers/`, listed in `PROVIDERS`; `tests/test_gateway.py` builds every provider's model and checks the lists agree. The package's docstring says how to add one.
- **Agents are adapters.** Everything Sensor knows about one agent (where it keeps sessions, its format, naming, Send, hooks) is its class in `backend/src/sensor/agents/`; the engine, API and interface go through `AGENTS` and never name an agent. [docs/agent-adapters.md](docs/agent-adapters.md) says how to add one, and `tests/test_adapters.py` runs every agent through the same checks.
- **Read-only.** Transcripts are opened for reading only. The one write outside the app's data folder is Steering's hooks, added to the tools' hooks files when the user turns it on and removed, exactly those, when they turn it off (`steer.py`).
- **Privacy.** A session's work goes only to the model the user picked, and only for projects they watch. Keep data in the app's data folder; never log transcript content.
- **Tests use synthetic transcripts** (`backend/tests/support.py`), never the real `~/.claude` or `~/.codex`. `support.no_real_homes` points every agent's sessions folder, and `CLAUDE_CONFIG_DIR` and `CODEX_HOME`, into the test's own folder.
- **Nothing read twice.** A stream's offset moves past what it read; what was written before Sensor watched is context, not reviewed.
- **Findings quote evidence.** `findings.keep_finding` drops a finding whose quote isn't in the evidence the review was given.
- **UI text is short and plain.**
- **Users hear about changes in CHANGELOG.md.** A change users will notice adds its line under `Unreleased`, written for them ([docs/RELEASING.md](docs/RELEASING.md#the-changelog)).
- **The API is local.** It answers only `127.0.0.1`/`localhost` hosts, refuses cross-site writes, and wants the session token the shell passes in `SENSOR_TOKEN`. Prompts go to the agents on stdin, never on the command line.
- **Routes that touch the engine's streams are async**, so they run on its event loop; blocking work (starting an agent) goes through `asyncio.to_thread`.

## Learnings

### Claude Code

- Claude Code writes each content block of a message as a line of its own, all with the message's `stop_reason`, so an `end_turn` waits for the rest of its message (`agents/claude.py`).
- Claude Code writes a helper's work to `<session>/subagents/agent-*.jsonl`: reviewed as part of the session, judged by the user's request.
- Claude Desktop rewrites `custom-title` and `agent-name` lines all the time, and `claude -p "/cmd"` ends with `system/local_command` and no reply: neither is activity, the second ends the turn. Runs started from Claude Desktop inherit `entrypoint: claude-desktop`, so a headless run can't be told apart by it.
- Claude Code records a message relayed from another session as a `user` line with `isMeta` and `origin: {kind: "peer", name, body}`, and a message sent while the agent works as an `attachment` of type `queued_command` (`commandMode` "prompt", the same `origin` when relayed). Background task notifications come as `origin.kind` "task-notification" and aren't requests.
- The Claude app runs its own, often newer, Claude Code and never shows a turn run beside it. Its session records (`~/Library/Application Support/Claude/claude-code-sessions/*/*/local_*.json`) map `cliSessionId` to its `local_` id, and `claude://code/continue?session=local_…` opens that session.
- A Stop hook that sends the agent back to work (Steering's does) writes, after the `end_turn` message: a `user` line with `isMeta` that starts "Stop hook feedback:", an `attachment` of type `hook_blocking_error` (`hookEvent` "Stop"), and a `stop_hook_summary` with `hookErrors`. That stop isn't the turn's end (`claude.blocked_stop`): the turn stays open, or opens again when its end was read before the hook answered. A hook that only failed is in `hookErrors` too, so the summary alone doesn't say. A stop read before the hook answered is reviewed as an end once; `Turn.ended` clears only the last message, so the real end is still judged with all the turn ran.
- Claude Code writes the agent's last message before it runs the Stop hooks, and waits for a Stop hook as long as its `timeout` allows (17 s in a live run). A chunk that ends on that message settles the turn's end (`finish_chunk`), so while a stop waits on Sensor for a running review the session isn't read and no review of it begins (`Engine.waiting`): read then, the end got a review of its own, of a turn the hook sent on.
- Claude Code's PostToolUse `additionalContext` lands in the transcript as an `attachment` (`hook_additional_context`). Codex 0.172 runs hooks from `hooks.json` or `-c hooks.*` only once the user has trusted them in Codex; untrusted hooks are skipped silently.
- Claude Code's persistent shell writes its current working directory into `cwd` on every line after a `cd`. `ctx.cwd` stays anchored to the session's starting folder (`agents/claude.py`) so `cd subdir` or `cd /tmp` doesn't split the session into extra projects, shift diff paths, or stop watching, while each `Bash` tool call still carries the line's `cwd` as `event.root` for `tree.py`.

### Codex

- Newer Codex versions write completed items (`event_msg` › `item_completed`) next to the model's own responses; once a file has items, its responses are skipped so nothing counts twice.
- Codex writes context as user messages wholly inside one tag (`<environment_context>…`); those aren't requests, but a request that starts with `<` is.
- `codex queue --thread` stores a message in `~/.codex/queue_1.sqlite`; with no Codex daemon running it's delivered the next time the thread runs, so a closed session is resumed with `codex exec resume` instead.
- A Codex thread open in the Codex app is held by the app's own Codex ("already has an active writer"), so `codex exec resume` fails. `codex queue --thread <id>` then `codex://threads/wake/<id>` makes the app run the queued message in that thread, open or not (`agents/codex.py`). Threads from the app say `originator: "Codex Desktop"`.
- Codex writes `originator` only on a rollout's first line; a stream saved without it reads it back on Send (`Codex.entrypoint`).

### Engine

- Polling: every file is looked at every `SCAN_SECONDS` (10 s); between those passes only files written in the last `FRESH_SECONDS` are (`engine.poll`, `files.restat`). Tests set `SCAN_SECONDS` to 0 in `support.py`.
- Projects in temporary folders aren't watched by default (`folders.temporary`), and pytest's `tmp_path` is one: `tests/support.py` clears `folders.TEMPORARY`. Synthetic sessions for the fixture use `/work/...`.
- Git can write a worktree's `.git` file with a relative `gitdir` (`worktree.useRelativePaths`); `folders.git_repository` resolves it against the worktree.
- A review's time limit is inside `engine.review`, around the model call: there a timeout is a failure that counts towards letting the batch go. Around the whole review it arrives as a cancellation, like the engine stopping, and was retried forever.
- A stream's saved row keeps its own request as `stream_request` (the request of its oldest pending work) apart from the context's latest `request`, and each pending diff's `root`.
- The menu bar waits on `GET /api/status?version=N&wait=25`, answered when `engine.changes` rings: ring it wherever something the menu bar shows can change. A session stops counting as working without anything happening, so the wait also ends then (`engine.working_ends`).
- `models.json` keeps only each model's release date from models.dev; parsing the whole registry held tens of megabytes.
- The OpenAI SDK wraps a response that says it's compressed but isn't in `APIConnectionError`, with httpx2's `DecodingError` as its cause, and Google's SDK raises httpx2 errors, not httpx's: `providers/errors.py` reads the cause chain and both.
- Lists load issues with `brief=true` (no evidence, summary or request); only an issue's own page and the prompts built from it need the full issue.
- Agents rewrite files with shell commands (a Python script, `sed -i`) about as often as with their edit tool, and a command records no diff: a file the batch's edits or commands name is diffed from the file itself (`tree.py`), from what a review last showed to what it holds now.
- A file is compared with what a review of its own turn last showed, else with what that turn started from, never simply with the commit: the checkout is looked at once as a turn begins (`Tree._look`), and a file that didn't hold what the commit has then (changed, staged, untracked) is remembered as it was. Otherwise the user's uncommitted work shows up as the agent's the first time a command touches the file.
- Everything `tree.py` remembers is one turn's own (`Start`), and `Start.shown` holds only what a review showed. Marking a file as shown when only its edit call's diff was shown lost whatever a command did to it in the same batch; one record shared by all turns made a turn's unreviewed change the next turn's starting point, and its late review then found nothing changed.
- A turn's end can be reviewed after the next turn began (a review was in flight) and after the agent committed, so a batch is compared with its own turn's start (`Engine._changes`, `Tree.starts`), and a file changed since that turn ended or the next began can't say: it holds more than the turn's work, so its edit calls' diffs stand. A helper's batch can wait behind the review of the turn's end, which took the end out of what waits: the session's stream keeps it (`Stream.over`). A file left for a later review keeps its edit calls' diffs (`Tree.kept`), shown only if the file can't say by then.
- A new session is first read up to `SCAN_SECONDS` into its first turn, after the turn's first changes. A file changed since the turn began can't say what it held before, even when it matches the commit again. A file an edit call made says so in its own diff (`Tree.made`); a file's birth time doesn't, since `sed -i` makes a new file.
- `tree.py` asks git only what reads its index, object store and ignore rules (`rev-parse`, `ls-tree`, `ls-files`, `cat-file`, `check-ignore`), with every transport denied. `git status` and `git diff` can run a clean filter named in the repository's config, which the agent can write, and Sensor runs outside the agent's sandbox. `check-ignore --stdin` fails for all its paths when one is in a submodule or past a link.
- Sent back at its stop for bugs with "Fix them", an agent did what 71 of 73 findings said, 15 of them wrong or a matter of taste, and rechecked its whole work each time (a study of 36 turns). That was a new review of the finished work at each stop, so no review that begins once the agent has stopped sends it back for a bug (`steer.NOT_ONCE_STOPPED`, a finding's `late`, `Engine._stopped`). A review already running when the stop comes is another matter: the stop waits for it (`Engine.hook`, `STOP_WAIT`), and a bug it finds, or one no tool call carried, goes to the agent there; a first version that handed over no bug at any stop left out 5 notes in 36 turns that were ready or seconds away, 2 of them naming the bug the turn failed on. The message says a finding can be wrong and to keep the fix small (`steer.message`, `frontend/src/sensor/prompts.ts`), and the prompt keeps medium and high for what the request asks or what broke.
- While a turn goes on, a review is sent only when a file changed (`Stream.held`); commands alone wait for a change, the turn's end, or `COMMANDS_WAIT_SECONDS`. Held commands pile up, so one review takes at most `COMMANDS_CAP` of them and the next the rest (`stream.take_batch`): cutting the oldest left them unread. A bug finding quotes the diff (`findings.keep_finding`): from a command's output alone it was the agent's own test run read back to it.
- A turn's first review waits `FIRST_WAIT_SECONDS` (20 s) at most, not a minute: in turns of about 80 s the first review started at 60 to 70 s and its bug finding came after the agent's last tool call, too late to hand over. Steering's limit of three findings a turn was used up in the first minutes of a 25-minute turn, and the finding that named the failing bug came later and was never sent: a note holds `STEERS_PER_NOTE`, the next tool call gets the rest, `STEERS_PER_TURN` (12) only ends a runaway, and a turn's stops are held for `HELD_PER_TURN` findings in all (`Engine.held`).
- One review names 15 of 57 known bugs in finished changes, and more effort, more models, code around the change or a second call to disprove findings didn't change that. Asked first what the change meets in the project and then to check each thing alone on concrete inputs, the same model names 28 with the review (`checklist.py`), for about five times the tokens: so it is a setting, off by default. Shown project code beyond the diff it named 30, not worth sending more of the project.
- The checklist's worker looks at the turn's files itself and asks once they were left alone (`Engine._checklist`, `checklist.SETTLED_SECONDS`): started only by the end of a change's review, its checks began after the agent's stop. The checks read the latest list there is while a new one is made: a list and then its checks take about two minutes, and the agent's last edit comes a median of 70 s before its stop. Nothing of it begins once the agent has come to a stop in the turn, also after a finding sent it on, so the turn's later stops wait for nothing new; and a stop waits only until there is a finding to hand over (`Engine._to_hand`).
- A command's `> file` makes the file empty while the command runs; a change with nothing to read isn't a change (`tree.changes`), or the batch isn't held and the review reads commands alone.
- A tool result keeps its first 500 characters and its last 1,000 (`transcripts.capped_result`): a test run says how it went in its last lines.

### Interface

[frontend/AGENTS.md](frontend/AGENTS.md) maps the interface and has its own learnings.

- The page skips a poll whose state is unchanged, so anything shown ahead of the engine (a save) clears `polls.last` (`frontend/src/sensor/store.ts`), and relative times follow `useNow`, ticked every 30 s, rather than the polls.

### Desktop shell

- A tray icon removed off the main thread is dropped there, and AppKit stops the app: `tray.rs` removes it in `run_on_main_thread`. Test turning it off and on in a built app.
- A handler given to `TrayIconBuilder::on_menu_event` is app-wide and stays after the tray is removed, so turning the menu bar icon off and on added another each time; `tray.rs` registers one in `start`, and every menu handler sees every menu's ids (the tray's start with `tray-`).
- `@available` in Objective-C needs `___isPlatformVersionAtLeast` from clang's runtime, which the Rust link doesn't include: `glass.m` looks up macOS 26 classes with `NSClassFromString` and sets new properties through key-value coding instead.
- The search field and sidebar button are AppKit views over the web view (`glass.m`); the page keeps an empty place for each (`data-glass`) and sends their rectangles on every layout change. An open dialog hides them, as they'd otherwise sit above it. The field is a plain NSTextField beside its own magnifier: an NSSearchField without its bezel edits text under the magnifier. NSGlassEffectView sizes its content view after the glass is placed, so the parts are arranged in the content view's `setFrameSize:`, not with autoresizing.
- The window is transparent with Liquid Glass behind the page, and the page repaints only after AppKit resizes the window, so a resize showed the glass through the strip not yet drawn. `glass.m` keeps an opaque backdrop in the content's colour under the web view (in `WryWebViewParent`), sized by AppKit with the window; the page sends its left edge and colour with every layout.
