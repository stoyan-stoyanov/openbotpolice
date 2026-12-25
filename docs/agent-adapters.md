# Agent adapters

Sensor watches Claude Code and Codex. Other coding agents keep arriving: opencode, Hermes, OpenClaw and more. This is how Sensor supports an agent, and how to add one.

## Why adapters

Sensor's review doesn't care which agent wrote a session. Each transcript becomes the same handful of events, and everything after that (reviews, findings, the store, notifications, search, the interface) only sees events. So everything Sensor knows about one agent is in one class, and adding an agent takes that module, a synthetic session and a shared test. The engine, the review and the interface don't change.

## What every agent becomes: events

| Event | What it is |
|---|---|
| `request` | The message that opens a turn: the user's, or a prompt Open Bot Police sent (Send, Fix all, Steering by itself), which the event says (`sent`: "user" or "own"). Such a prompt adds to the user's request and isn't one itself: an adapter tells it by the line `wake.message` puts first (`wake.sender`) and passes who sent it to `open_turn` |
| `added` | A message the user sent while the agent worked, or their answer on a card the agent put to them, with its question (`transcripts.answered`, `answer_text`) |
| `call` | A command or tool call, with its arguments. A shell command also says the folder it ran in (`call_event(..., shell=folder)`): the files it names are looked at for changes it made, which no edit call records |
| `result` | What the call returned, marked when it failed, and when the agent's tool recorded that it asked the user about the call and they allowed it (`result_event(..., allowed=True)`). A long one keeps its start and its end (`capped_result`) |
| `diff` | A change to a file, as a unified diff, with the folder it's relative to |
| `said` | The agent's message to the user |
| `reasoning` | The agent's reasoning, where the agent writes it down |
| `end` | The end of the turn |

Parsing also fills a `Context`: the session's folder, branch, title, id, the agent's access, whether the turn is open, the latest request, and whether the file belongs to a helper. Adapters produce events and fill the context; nothing else in Sensor reads a transcript.

## The adapter

Each agent is a class in `backend/src/sensor/agents/<id>.py`, listed in `agents/__init__.py`. Sensor creates one per agent with the folder it reads (the agent's own default, or one a test passes).

| Part | What it says | Claude Code | Codex |
|---|---|---|---|
| `id`, `name`, `tag` | How the API, the interface and its tag name it | `claude`, Claude Code, Claude | `codex`, Codex, Codex |
| `home()` | Where it keeps sessions, honouring its own variables | `$CLAUDE_CONFIG_DIR/projects` | `$CODEX_HOME/sessions` |
| `discover()` | Its session files now, each with its session and whether it's a helper's | `<folder>/<id>.jsonl`, helpers in `<id>/subagents/` | `YYYY/MM/DD/rollout-*.jsonl` |
| `parse(record, ctx)` | One record's events | Content blocks, tool results with patches | Responses or completed items |
| `finish(ctx, at)` | Events held until a chunk of lines is read | An end of turn waiting for the rest of its message | Nothing |
| `turn_marks` | Text a line must hold to open or end a turn, to skip the rest quickly when reading backwards | | |
| `identify(ctx)` | The session and helper flag once the file says them | Its place on disk says it all | `session_meta` names the thread and its parent |
| `title(ctx)` | A name the agent keeps outside the session | | The session index |
| `entrypoint(path, ctx)` | What runs the session: its app or a command | From each line | From the first line, read again if missing |
| `repository_of(folder)`, `worktree(folder)` | The repository of one of its worktree folders that's gone; a worktree's repository and name, for display | `<repo>/.claude/worktrees/<name>` | The other worktrees of that name; no display name |
| `send(send)` | How a prompt gets into a session that isn't open, given a `handoff.Send` | `claude --resume <id> -p` | `codex queue` and the app's wake link, or `codex exec resume` |
| `held(session_id)` | Whether a program has the session open now, by the agent's own records | Its records of its running processes | Not told here: `send` reads the thread's lock itself |
| `hooks_file()`, `hook_events`, `hook_answer()` | Where Steering adds Sensor's hooks, which hook events Sensor answers, and how | `settings.json`; `PostToolUse` and `Stop` | `hooks.json` with the same events, subject to Codex approval |
| `wake_events`, `wake_entry`, `wake_hosts`, `wake_kept`, `wake_again`, `wakes()` | The hook that waits in an open session for a prompt: the events that start it, what its entry adds, where a person has a session open, how a tool that keeps one open shows on the command line, what the hook's input holds when its event came in the middle of a session, and whether the hook can start a turn there | `SessionStart` and `Stop`, with `asyncRewake`; the terminal UI, the Claude app, and a tool that feeds it messages and takes its permission prompts | None: Codex queues a prompt itself |

Anything an adapter leaves out has a plain default: no title, no helpers, nothing to send (a send fails, saying so), no steering, no waiting hook.

`transcripts.py` has what parsing needs, so every agent's events read alike to the model: `open_turn` and `end_turn` for a turn's start and end, `call_event` and `result_event` for the `[call id] …` and `[result id] …` lines, `file_diff` and `capped_diff` for changes, and the caps on how much of each is kept.

### Reading

For now an agent writes each session as JSON lines appended to a file. The engine reads each file from where it left off, by byte offset, and keeps that offset with the session. It reads a large file only near its end and finds the latest turn by reading backwards. All of that is the same for every JSONL agent, so it stays in the engine.

Not every agent writes JSONL any more. opencode, Hermes and OpenClaw keep sessions in SQLite. Supporting them needs a second way to read:

- A reader per format. The JSONL reader is today's code, moved out of the engine. A SQLite reader opens the database read-only and asks for rows after a cursor: a row id, or an update time where the agent rewrites rows (opencode updates a reply's parts while it streams).
- The saved byte offset becomes an opaque cursor. Existing rows load as `{"offset": n}`.
- A read-only connection to a database in WAL mode can still touch the agent's `-shm` file. The README's read-only promise needs a line on that.

This is built with the first database agent rather than before, so its shape comes from a real format.

### Sending and steering

`send` gets a `handoff.Send` (the session's id and folder, the prompt, whether the session is in use, and what runs it) and returns one of three outcomes, the same for every agent: `handoff.started`, `queued` or `failed`, which says why (the session's folder is gone, the agent isn't installed). Nothing is copied for the user to paste. `Send.start(args)` runs the prompt as a new turn without a window, with the user's own settings and the prompt on stdin. The shared part is in `handoff.py`: one send per session at a time, runs Sensor started and how they ended, logs, and an environment without Sensor's token.

A session that's open takes a prompt where it's open when the agent has a waiting hook (`wake.py`), which Sensor adds to the agent's hooks file by itself for as long as the agent is watched (`wake.sync`). Claude Code runs a hook with `asyncRewake` in the background and, when it ends with code 2, gives the agent what it printed as a turn of its own. Sensor's hook starts with the session and at each stop, and asks the engine again and again whether the user sent that session a prompt. The engine hands one over only while the agent is at rest: given in the middle of a turn it was read as a note beside the task and left undone, so a prompt sent while the agent works waits for its stop (`queued`). The hook stands down at once in a run given its one prompt, which would hold its answer back for it, waits where a tool keeps the session open for a person (`wake_kept`), and ends with its session. Each event starts a process of its own and the agent ends none of them, so only the newest waits: the engine tells an older one to end, and with Open Bot Police closed the hooks see to it themselves, through a file in `waiters/` that names the newest one its agent's process started. A hook started in the middle of a session (`wake_again`: Claude Code's `SessionStart` after a compaction) leaves the one that waits there in place. In the Claude app a hook from the session's start can't start a turn (the app holds a wake until the first message sent in it), so only one started at a stop is counted on (`ClaudeCode.wakes`). `Engine.send` tries `Waker.send` first, which answers nothing when the session has no hook waiting. Then, if the agent's records say the session is open all the same (`held`), the prompt is kept for it (`Waker.hold`): the hook its agent starts at its next stop takes it, or the agent's `send` runs it once the session has closed. Only a closed session goes to the agent's `send` at once.

A turn run without a window gets the session's own access and no more (`Send.access`): Claude Code's permission mode (`claude.resume_mode`), Codex's sandbox (`codex.resume_sandbox`). Without it such a run can't edit, and still ends well.

Steering is off by default and configured separately for each agent. The adapter’s `hooks_file()` locates the file to update. Disabling Steering removes only the entries for this app. On upgrade, the old switch applies only to Claude Code.

Codex reads `$CODEX_HOME/hooks.json` (normally `~/.codex/hooks.json`). The user must [review and trust both hooks](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) in Codex Settings → Hooks or via `/hooks` in the CLI. Open Bot Police never grants trust. Settings shows which events have reached the app since launch. `PostToolUse` adds context and `Stop` can ask the agent to continue. A hook with a different turn ID cannot take the previous turn’s findings.

## The API and the interface

- `GET /api/state` lists the agents in order: id, name, tag, folder, whether that folder exists, and whether it can be steered. Each session says whether it's `listening` (a prompt sent now reaches it where it's open) and since when it has `rested`, and each finding when it was `sent`.
- `source` is a string checked against the registry, not a fixed list.
- The interface takes names, tags, order and behaviour from that list. Adding an agent changes nothing there, apart from an optional tag colour in `sensor.css`.

## Testing an adapter

Each agent has a synthetic session builder in `backend/tests/support.py`, like `claude_turn` and `codex_turn`: one turn with a request, an edit, a test run, its result, a message and the end. `tests/test_adapters.py` lists each agent's builder in `SESSIONS`, fails if a registered agent has none, and checks the same things for each:

- the turn's events, in order;
- the session's folder and id;
- a reviewed change with its diff;
- nothing reviewed twice after a restart.

A new agent registers its builder there. Agent-specific cases go in that agent's own tests.

## Adding an agent

1. Write `agents/<id>.py`: a class with at least `id`, `name`, `tag`, `home()`, `discover()` and `parse()`. `agents/claude.py` and `agents/codex.py` are worked examples.
2. Add it to `AGENTS` in `agents/__init__.py`.
3. Add a session builder to `tests/support.py` and list it in `SESSIONS` in `tests/test_adapters.py`. Tests already read the new agent's sessions from a folder of their own (`support.no_real_homes`); if the agent keeps other files by an environment variable of its own, point that variable into the test's folder there too.
4. Keep development away from your real sessions as well: give the agent a folder in `scripts/dev.mjs`'s fixture environment, and a synthetic session in `scripts/fixture_sessions.py`.
5. Optionally: `send`, the hooks, a tag colour in `sensor.css`, and a line in the README.

Every adapter ships in the app and is reviewed in its pull request. Sensor doesn't load adapters at run time: the engine reads private transcripts, and a plugin system would let any installed package do the same.

## Roadmap

What follows is planned, not built.

### Next agents

These notes come from each project's docs and source as of December 2026. All three changed their storage this year, so check again before building.

| | Hermes | opencode | OpenClaw |
|---|---|---|---|
| Sessions | `$HERMES_HOME/state.db` (`~/.hermes`), tables `sessions` and `messages` in chat form | `~/.local/share/opencode/opencode.db` (`OPENCODE_DB`), `session_v2`, `session_message`, `session_part`; parts are rewritten while streaming | `~/.openclaw/agents/<agent>/agent/openclaw-agent.sqlite`, `transcript_events` in JSON or zstd-compressed; the Gateway can use PostgreSQL |
| Diffs | `patch` returns one; `write_file` doesn't | `edit` carries a unified diff | Not confirmed |
| Helpers | `parent_session_id`, which compression splits also use | `parent_id` | `agent:<id>:subagent:<uuid>` session keys |
| Send | `hermes chat --resume <id> -q`; the API server refuses sessions the CLI owns | `opencode run --session <id>`, or `POST /api/session/:id/prompt` | `openclaw agent --session-id <id> --message` |
| Steering | Shell hooks in `config.yaml`; `pre_llm_call` adds context | TypeScript plugin | TypeScript plugin |
| Fit | Easiest: plain rows, a branch column, shell hooks | Good, with the cleanest API | Hardest: its docs point to the Gateway's accessor or exports rather than the database |

Suggested order: Hermes first, which also brings the SQLite reader, then opencode, then OpenClaw.

### Plan

1. **Adapters for Claude Code and Codex.** Done. Everything agent-specific in the engine, the API and the interface goes through the registry, Sensor works as before, and the existing tests pass unchanged apart from where they import from. Three agent-specific details are left:
   - the review prompt's first line names Claude Code and Codex. Each review already says which agent it's about, but the line changes what the model reads, so it changes with an eval run;
   - the interface's display name of a worktree (`<repo> · worktree <name>`) knows only Claude Code's worktree folders; notifications ask each agent (`Agent.worktree`);
   - tag colours in `sensor.css`. A new agent gets the plain tag until it has one.

   A new agent is off until the user turns it on in Settings › Sources: Sensor doesn't start reading a tool's sessions just because an update added it.
2. **The first database agent.** Readers, the opaque cursor, and the agent itself.
3. **More agents**, one pull request each.
