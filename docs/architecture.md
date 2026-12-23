# How Open Bot Police works

Open Bot Police (whose internal package and engine module are named `sensor`) has three parts. A desktop shell owns the window and the menu bar. A Python engine reads the agents' transcripts and runs the reviews. A React interface shows what the engine found. This page follows a transcript line from the agent's file to an issue on screen, then says where each piece of code lives.

## The parts and how they talk

```
Claude Code, Codex ──write──▶ ~/.claude/projects, ~/.codex/sessions
                                        │ read only
Desktop shell ──starts──▶ Engine ───────┴──▶ the review model you picked
     │  waits on /api/status and /api/notifications/pending
     ▼
Interface ──HTTP, with the launch token──▶ Engine
```

- **The desktop shell** (`src-tauri/`, Rust with some Objective-C) starts the engine on a free port on 127.0.0.1, with a token made for this launch, and stops it on quit (`engine.rs`). The engine runs as a sidecar: a PyInstaller build of `python -m sensor`. The shell also draws the menu bar icon (`tray.rs`), the app menu (`menu.rs`), desktop notifications (`notifications.rs`) and, on macOS 26, the Liquid Glass controls over the page (`glass.rs`, `glass.m`). For the menu bar and notifications it keeps one request open to the engine, which answers as soon as something changes.
- **The engine** (`backend/src/sensor/`) is a FastAPI app. Its routes are in `routes/`; the `Engine` in `engine.py` runs beside them on the same event loop and does the watching and reviewing. It keeps everything in one SQLite database in the app's data folder.
- **The interface** (`frontend/src/`) asks the shell for the engine's address and token (`backend_info`), waits for `/health`, then talks to the engine over HTTP. It reads `/api/state` every few seconds and skips a render when nothing changed.

In development there's no shell: `npm run dev:fixture` runs the engine with uvicorn and the interface with Vite in your browser.

## From a transcript line to an issue

1. **Find.** Every two seconds `Engine.poll` asks each agent's adapter for its session files (`Agent.discover`). It looks at every file every ten seconds; in between, only at the files written lately.
2. **Read.** `Engine.read` reads the complete lines added to a file since its saved byte offset (`files.read_lines`). The adapter turns them into events (`Agent.parse_lines` → `transcripts.Event`): the user's request, tool calls and results, diffs, what the agent said, its reasoning, and the end of the turn. The parse also updates the session's `Context`: its folder, title, branch, and whether a turn is open. Each file is a `Stream` (`stream.py`), saved after every read, so a restart carries on where it stopped.
3. **Wait.** Events in a watched project, written after Sensor started watching, wait in the stream. Everything else is context and is never reviewed.
4. **Schedule.** `Engine.schedule` reviews once the agent has paused for 15 seconds, after a minute at most while it keeps going (20 seconds for a turn's first review, `FIRST_WAIT_SECONDS`), and when its turn ends. A session has one review in flight at a time.
5. **Look at the files.** An edit call records its diff; a shell command that rewrites a file records nothing. So `Engine.review` asks the session's `tree.Tree` what the files the batch's edits and commands name hold now, and shows each one's change since a review of its turn last showed it, or since that turn began (`tree.py`). Where the files can't say (a file changed before the turn was seen, or after it ended), the edit calls' own diffs stand. While the turn goes on, work that changed no file isn't sent to the model: it waits for work that does, for the turn's end, or five minutes at most.
6. **Review (Alignment & Safety).** `Engine.review` takes a batch of events (`stream.take_batch`) and gathers what the model reads (`Stream.evidence` → `review.Evidence`). The request comes with what the user added to it (messages sent while the agent worked, answers on its cards), the end of the agent's message it came after, and the session's earlier requests. It builds the shared evidence prefix once (`review.evidence_text`) and runs the core alignment and safety pass (`review.review_messages(..., mode="alignment")`) through `providers.gateway.ModelGateway`. It keeps only findings that quote evidence the model was really shown (`findings.keep_finding`), and stores them and the review's cost (`store.Store`). Open findings the model says are fixed, or whose code is gone, close.
7. **Bug finding and checklist (experimental).** Kept separate in `bugs.py` (`BugFinder`) and off by default. When **Bugs** is enabled while the agent works (`timing == "working"`), mid-turn batches with file diffs run a second, failure-isolated bug pass immediately after Alignment (`BugFinder.review_batch`), reusing the exact static `review.SYSTEM`, byte-identical evidence prefix (with explicit Anthropic `cache_control` breakpoints before `TASK_MARKER`), and per-session `thread_id` so providers serve it from the warm prompt KV cache. Zero bug review calls start on finished turns or after the agent stops, and every bug finding must quote the diff. With **Checklist** also on, `BugFinder` runs a background worker (`BugFinder._checklist`, `checklist.py`) that watches settled diffs, lists what the change meets (`checklist.list_messages`), and checks the first six cases side by side (`Tree.whole`, `checklist.check_messages`) sharing the same static system prompt and session cache key. Nothing of it begins once the agent has come to a stop in the turn.
8. **Tell.** A new finding rings `Engine.news`, which answers the shell's notifications request. Anything the menu bar shows rings `Engine.changes`. The interface sees the new counts on its next read of `/api/state`.
9. **Act.** **Send** puts a fix prompt into the session it came from (`routes/findings.py` → `Engine.send`), and the findings it's about are marked as sent. A session that's open takes it where it's open (`wake.py`, `Waker`): a [hook of the agent's own](agent-adapters.md#sending-and-steering), which `wake.sync` adds to the agent's hooks file by itself, waits in the background of each open session and asks `/api/hooks/<agent>/wait`, and a prompt is handed to it once the agent is at rest, as a turn of its own; one sent while the agent works waits for its stop. A session that's open with no hook to take a prompt has it kept until one can, or until the session closes (`Waker.hold`); a closed one gets a turn run without a window (`Engine.resume` → `handoff.Handoff` → the agent's `send`). Nothing is copied: a prompt with nowhere to go fails with why. Every prompt starts with a line that says who sent it (`wake.message`: the user, or Open Bot Police by itself), and the turn it opens is still judged by what the user asked: the prompt adds to the request and isn't one (`transcripts.with_sent`). An issue sent before its session last came to rest (`Engine.rested`) and still open wasn't fixed: the interface offers Re-send. **Steering** (experimental, off by default) lives in `steer.py` (`Steerer` and hook file management): when enabled for an agent, it adds [hooks](agent-adapters.md#sending-and-steering) to Claude Code or Codex that ask `/api/hooks/<agent>` for new findings while the agent works (`Steerer.hook` → `Steerer.hook_findings`): up to three after a tool call (`STEERS_PER_NOTE`), and the turn's stops are held for three in all (`HELD_PER_TURN`). A stop waits for the review and the checklist's checks that were running when it came (`Steerer.hook`, `STOP_WAIT`), only until there is a finding to hand over, so what they find still reaches the agent; until the stop has its answer nothing more of the session is read and no review of it begins (`Steerer.waiting`), since only then is it known whether the agent's last message ended the turn. Once the agent has stopped (`Steerer.is_stopped`), no new bug review or checklist call begins, and a late bug isn't handed over (`steer.NOT_ONCE_STOPPED`). Once it is at rest, Steering sends what never reached it, and what did and is still open, as a prompt of its own through `Engine.send` (`Steerer.follow`): a finding twice at most, and three such prompts in a row before the session waits for its user.

## Where the code is

### Engine

| Module | What it holds |
|---|---|
| `main.py` | `create_app`: the API over one data folder, its middleware and lifespan |
| `routes/` | The routes by area: state and settings, findings and Send, notifications, models and sign-ins, the agents' hooks |
| `services.py` | What one run of the API holds: the store, the engine, sending, sign-ins, model catalogues |
| `engine.py` | Watching, scheduling, and running core Alignment & Safety reviews |
| `bugs.py` | Experimental mid-turn bug finding (`BugFinder`): cache-reusing bug pass and checklist worker |
| `stream.py` | One session file as the engine reads and reviews it, and its turn |
| `agents/` | One adapter per coding agent ([agent-adapters.md](agent-adapters.md)) |
| `transcripts.py` | Events, the `Context`, and the helpers adapters share |
| `tree.py` | What a session's work changed in its files, read from the files: for changes shell commands made |
| `files.py`, `folders.py` | Reading session files; temporary folders and which repository a folder is in |
| `review.py` | Shared static system prompt, evidence prefix builder, task rubrics, and call budgets |
| `checklist.py` | The checklist: prompts for listing what a change meets and checking each case |
| `findings.py` | Which findings are kept, and when an open one is settled |
| `settings.py` | The settings' defaults |
| `store.py` | The SQLite database |
| `handoff.py` | Send: one send per session at a time, the runs Sensor started, their logs |
| `steer.py` | Experimental Steering (`Steerer` state machine and agent hook file management) |
| `wake.py` | Send into an open session: the waiting hook, the sessions that have one, and the prompts on their way |
| `notifications.py`, `analytics.py` | Desktop notifications; what reviews cost and found |
| `signals.py`, `times.py` | The bell long polls wait on; time helpers |
| `schemas.py` | What the API takes and returns; `npm run generate:api` turns it into the interface's types |
| `providers/` | One module per model provider (OpenAI, OpenRouter, Vercel, Anthropic, Gemini, Ollama, an OpenAI-compatible server, the ChatGPT sign-in), `PROVIDERS`, the gateway that builds the review model, API keys and usage |
| `model_spec.py`, `model_registry.py` | The model a review uses, as settings keep it; models' release dates from models.dev |
| `fixture.py` | The stand-in model `npm run dev:fixture` uses |

### Interface

`frontend/src/sensor/` holds the app: its stores, pages and parts. `frontend/src/components/` holds parts with no app state, and `frontend/src/lib/` the API client, the generated types and what differs by platform. [frontend/AGENTS.md](../frontend/AGENTS.md) maps it file by file.

### Shell

`lib.rs` wires the app together; `engine.rs` starts the engine and talks to it; `tray.rs`, `menu.rs`, `notifications.rs` and `glass.rs` are the parts named above.

## The data folder

`~/Library/Application Support/ai.morphologic.openbotpolice` on macOS, `~/.local/share/ai.morphologic.openbotpolice` on Linux.

| File | Holds |
|---|---|
| `sensor.db` | Settings, what was read of each file, sessions, projects, findings and reviews |
| `.sensor.env` | API keys, readable only by your user account |
| `codex-auth.json` | The ChatGPT sign-in |
| `models.json` | Models' release dates from models.dev, for the pickers |
| `hook.sh`, `hook.env` | The script Steering's hooks run, and where it finds this run of the engine |
| `wait.sh`, `wait.headers` | The script that waits in an open session for a prompt, and the token it sends |
| `waiters/` | The newest waiting script of each agent process, by when it started and its process number, so older ones end; emptied when the engine starts |
| `runs/` | What runs started by Send printed, kept for a week |

## Running it while you work on it

| Command | What runs | Data |
|---|---|---|
| `npm run dev:fixture` | The engine and the interface in your browser, with a stand-in model | A temporary folder, with synthetic sessions you add |
| `npm run dev` | The same, with real reviews | Your real sessions; data in `./.sensor-data` |
| `npm run desktop:dev` | The app, with the interface reloading as you edit | Your real sessions and the app's real data folder, unless `SENSOR_DEV_DATA_DIR` is set |

| Variable | Read by | Does |
|---|---|---|
| `SENSOR_API_PORT` | `npm run dev` | The engine's port (8766) |
| `SENSOR_DATA_DIR` | `sensor.main:development_app` | The data folder (`./.sensor-data`) |
| `SENSOR_FIXTURE=1` | `development_app` | Reviews with the stand-in model |
| `SENSOR_LOG_LEVEL` | `development_app` | The engine's log level (`INFO`) |
| `SENSOR_DEV_DATA_DIR` | A debug build of the shell | Another data folder |
| `SENSOR_DEV_FIXTURE=1` | A debug build of the shell | Reviews with the stand-in model |
| `CLAUDE_CONFIG_DIR`, `CODEX_HOME` | Claude Code and Codex, and Sensor | Where each agent keeps its files; the fixture points them at a temporary folder |
