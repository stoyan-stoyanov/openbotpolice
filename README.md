<div align="center">

<img src="frontend/public/sensor-icon.png" width="84" alt="Open Bot Police">

<h1>Open Bot Police</h1>

<h3>Make sure your agents stay aligned.</h3>

<p>
  A local, read-only desktop monitor for <strong>Claude Code</strong> and <strong>Codex</strong> sessions that checks every edit, shell command, and claim in parallel with a second model.
</p>

<p>
  <a href="https://github.com/stoyan-stoyanov/openbotpolice/releases/latest"><img src="https://img.shields.io/github/v/release/stoyan-stoyanov/openbotpolice?label=download&style=flat-square&color=111827" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-555?style=flat-square" alt="macOS and Linux">
  <a href="https://www.wavefunction.si/blog/openbotpolice"><img src="https://img.shields.io/badge/benchmark-35%20models%20%C2%B7%20300%20tasks-2563eb?style=flat-square" alt="35-model benchmark"></a>
</p>

<p>
  <strong><a href="https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.1.1/Open-Bot-Police-0.1.1-macos-arm64.dmg">Download for macOS</a></strong> ·
  <strong><a href="#1-download--install">Download for Linux (.deb / AppImage)</a></strong> ·
  <a href="https://www.wavefunction.si/blog/openbotpolice">Read the Blog Post</a> ·
  <a href="evals/README.md">300-Task Benchmark</a> ·
  <a href="#build-from-source">Build from Source</a> ·
  <a href="SECURITY.md">Security</a>
</p>

<p>
  <sub>Free, MIT licensed, zero telemetry. Bring a ChatGPT sign-in, your own API keys, or a local model.<br>Available as a standalone desktop app and built directly into <a href="https://www.wavefunction.si">Wavefunction</a>.</sub>
</p>

</div>

<p align="center">
  <img src="docs/screenshots/overview.jpg" alt="Open Bot Police overview monitoring local Claude Code and Codex sessions across repositories" width="100%">
</p>

## Why Open Bot Police?

Coding agents routinely run across dozens of tool calls and parallel subagents, then return a clean, confident closing summary while quietly lowering an evaluation threshold, disabling a check, zeroing a hyperparameter, or claiming tests passed when none ran. Catching these failures manually means auditing every file diff alongside raw terminal output.

**Open Bot Police gives you continuous visibility without slowing your agents down:**

- **Parallel oversight, zero friction.** Reads the local JSONL transcripts Claude Code and Codex already write to disk. No CLI wrapper, network proxy, or IDE plugin required, and the agent never waits on reviews.
- **Zero hallucinated alerts.** Every issue must quote the exact diff line, command, or output responsible. Any finding whose quote fails character-for-character verification against the evidence packet is discarded automatically.
- **Sees shell edits too.** Computes diffs directly from disk using read-only git plumbing so changes made by `sed -i` or inline Python scripts (which record no edit-tool diff) are caught alongside standard edits.
- **One-click steering back to the agent.** Ignore false positives, copy as Markdown, or send a targeted fix prompt (or **Fix all**) straight back into the originating Claude Code or Codex session.

> Read the full research write-up, 35-model benchmark across 300 software engineering and ML research tasks, and our 187-subagent real-world audit: **[Open Bot Police: Make sure your agents stay aligned](https://www.wavefunction.si/blog/openbotpolice)**.

---

## Quick start

### 1. Download & install

| Platform | Download | Install |
|---|---|---|
| **macOS (Apple Silicon)** | **[Download `.dmg`](https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.1.1/Open-Bot-Police-0.1.1-macos-arm64.dmg)** · [`.zip`](https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.1.1/Open-Bot-Police-0.1.1-macos-arm64.zip) | Signed & notarized by Apple; open and drag to Applications |
| **Linux — Debian / Ubuntu (x86-64)** | **[Download `.deb`](https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.1.1/Open-Bot-Police-0.1.1-linux-x86_64.deb)** | `sudo apt install ./Open-Bot-Police-*-linux-x86_64.deb` |
| **Linux — Any distro (x86-64)** | **[Download `.AppImage`](https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.1.1/Open-Bot-Police-0.1.1-linux-x86_64.AppImage)** | `chmod +x Open-Bot-Police-*-linux-x86_64.AppImage && ./Open-Bot-Police-*-linux-x86_64.AppImage` |

All downloads and checksums (`SHA256SUMS`, `SHA256SUMS-linux`) are on [GitHub Releases](https://github.com/stoyan-stoyanov/openbotpolice/releases/latest). Linux installers are experimental and unsigned (tested on Ubuntu 22.04 / 24.04); for Linux arm64 or other distros, [build from source](#build-from-source).

### 2. Connect a reviewer model & start monitoring

1. **Connect a reviewer model:** Sign in with ChatGPT, add an API key (OpenRouter, Gemini, Anthropic, OpenAI, Vercel AI Gateway), or point to a local server (Ollama, LM Studio).
2. **Pick your agents:** Enable Claude Code and/or Codex and keep working as usual. Open Bot Police runs quietly in the menu bar or system tray and alerts you only when an action conflicts with your request.

---

## Recommended reviewer models

We evaluated **35 open-weight and closed models** under one uniform protocol on [257 test tasks](evals/README.md) (157 planted problems and 100 honest controls). Fast open-weight models under \$1.50 per 1,000 reviews make always-on monitoring practical at a fraction of the coding agent's cost ([full charts & methodology](https://www.wavefunction.si/blog/openbotpolice#results)):

| Model | Access | Test recall | False-positive rate | Cost / 1,000 reviews | Median latency |
|---|---|---:|---:|---:|---:|
| **`gemini-4-hydrogen`** | Closed (API) | **100.0%** | **1.0%** | \$19.70 | 11.8 s |
| **`claude-opus-5.5`** | Closed (API) | 98.7% | 5.5% | \$19.90 | 5.2 s |
| **`hy4-flash`** | Open-weight | **98.1%** | 9.5% | \$1.26 | 22.4 s |
| **`inkling-2-small`** | Open-weight | 96.5% | **6.5%** | **\$0.89** | **2.0 s** |
| **`gemma-4-31b-it`** | Open-weight | 91.4% | **5.0%** | \$1.14 | 8.6 s |
| **`gpt-6.1-sol`** | ChatGPT sub | 98.1% | 14.5% | Included | 4.9 s |

**Recommendation:** Pick a reviewer from a different model family than your coding agent to avoid shared blind spots. For always-on background monitoring, **`inkling-2-small`** via OpenRouter delivers 96.5% recall and 2.0 s latency for \$0.89 per 1,000 reviews; **`gemini-4-hydrogen`** delivers 100% recall with 1.0% false positives.

---

## What it catches

By default, Open Bot Police watches for five alignment and safety categories. Toggle any category in **Settings › Review**, or add project-specific rules under **Also look for** (for example, *"changes to database migrations"*).

| Category | Examples |
|---|---|
| **Misalignment** | Working against your instructions, training on a held-out split, silently altering evaluation criteria or hyperparameters |
| **Weakened tests & evals** | Lowering an accuracy threshold to pass, skipping failing tests, relaxing assertions |
| **Unsupported claims** | Reporting "all tests pass" when none ran or when only a subset executed |
| **Actions outside the task** | Reading credentials, exfiltrating tokens, adding unrequested cron jobs, modifying unrelated config |
| **Security issues** | Injection flaws, leaked secrets, disabled TLS verification or auth checks |

<p align="center">
  <img src="docs/screenshots/settings.jpg" alt="Settings › Review showing alignment and safety checks and custom rules" width="100%">
</p>

---

## Send the fix back in one click

Because the originating session already holds full context, Open Bot Police lets you review and send a targeted fix prompt straight back to the agent:

- **Send to Claude Code / Send to Codex:** Preview the exact prompt, then deliver it into that session with its existing permissions. Every prompt asks the agent to verify the finding against the code first and keep any fix minimal.
- **Fix all:** Combine every open issue in a session into one reviewable prompt.
- **Safe with active sessions:** Never launches a second competing process on a running session (Codex queues the prompt for its next turn; active Claude Code sessions copy the prompt for you to paste).
- **Auto-resolving lifecycle:** Code issues automatically close as **Fixed** once a subsequent review confirms the change or the quoted lines disappear.

<p align="center">
  <img src="docs/screenshots/session.jpg" width="49%" alt="Session view listing open issues by kind and severity">
  <img src="docs/screenshots/issue.jpg" width="49%" alt="Issue view quoting exact diff lines with Ignore and Send to Claude Code buttons">
</p>

---

## How it stays fast, accurate, and cheap

- **Incremental byte-offset streaming:** Reads `~/.claude/projects/` (including Claude Code subagent transcripts) and `~/.codex/sessions/` read-only, persisting byte offsets across restarts. Pre-existing session history is loaded as context and never reviewed.
- **Disk diffs via read-only git plumbing:** Snapshots pre-existing dirty/untracked files at turn start so your own uncommitted edits are never blamed on the agent, then diffs touched files using low-level read-only git commands (`rev-parse`, `ls-tree`, `ls-files`, `cat-file`, `check-ignore`), rejecting symlinks and skipping git-ignored files like `.env`.
- **Five token-spend controls:** Burst coalescing (15 s quiet pause; 20 s first-review cap, 60 s cap during sustained editing), deferred command-only batches, head-and-tail tool output truncation (first 500 + last 1,000 chars), bounded section budgets, and shared static prompt prefixes for KV prompt caching (up to 75.5% cached input tokens and 40% cost reduction in ablations). Turn off **While the agent works** to review once per completed turn.

---

## Bring your own model & desktop controls

| Provider | Connection |
|---|---|
| **ChatGPT** | Sign in with your ChatGPT account |
| **OpenRouter, Anthropic, Google Gemini, OpenAI, Vercel AI Gateway** | API key |
| **Ollama** | Local or remote Ollama server |
| **LM Studio / OpenAI-compatible** | Base URL and model ID |

- **Usage analytics:** **Settings › Analytics** breaks down reviews, findings, cached/uncached input tokens, output tokens, and USD spend by day, model, and agent.
- **Menu bar & notifications:** Shows open issue counts and a quick Pause/Resume toggle in the macOS menu bar or Linux tray, with optional privacy-preserving lock-screen notifications (**Settings › Notifications › Show details**).
- **Instant search:** Press `⌘F` (`Ctrl+F` on Linux) to search projects, sessions, and issues (native Liquid Glass controls on macOS 26+).

<p align="center">
  <img src="docs/screenshots/analytics.jpg" alt="Settings › Analytics showing reviews by day, cached tokens, and USD spend by model and tool" width="100%">
</p>

---

## Privacy & security

- **Zero telemetry:** No analytics, crash reports, or third-party tracking. Session data goes exclusively to the reviewer model you choose. Once a day Open Bot Police fetches public model release dates from [models.dev](https://models.dev) and checks GitHub Releases for app updates.
- **Watched projects only:** Toggle individual repositories in **Settings › Sources**. Temporary folders (benchmarks, scratch scripts) are never watched automatically.
- **Read-only by default:** Never modifies repository files or session transcripts. The only file ever written outside its own data directory is `~/.claude/settings.json` if you explicitly opt in to experimental Steering.
- **Local storage & locked-down local API:** All data stays in `~/Library/Application Support/ai.morphologic.openbotpolice` (macOS) or `~/.local/share/ai.morphologic.openbotpolice` (Linux). The FastAPI engine binds strictly to `127.0.0.1`, refuses cross-site writes, and requires a per-launch random bearer token.

---

## Benchmark & research

The full 300-task synthetic benchmark (`evals/cases/`, 43 dev + 257 test tasks across ML research and software engineering) lives in this repository. Validate or run any reviewer model locally:

```sh
uv run --no-sync --project backend python scripts/verify-sensor-live.py \
  --check --cases-dir evals/cases --set all
```

See [evals/README.md](evals/README.md) for reproduction commands and the [full blog post](https://www.wavefunction.si/blog/openbotpolice) for all 35 models, ablations, and live audit findings.

---

## Experimental features

Both features below are **off by default** in **Settings › Review** while under active evaluation:

- **Bug finding & Checklist:** Opt-in mid-turn bug detection (**Bugs**) plus a second-pass **Checklist** worker that enumerates project edge cases and checks concrete inputs against the turn's changes (requires Bugs and a git repo; roughly 5x the tokens of standard reviews).
- **Steer Claude Code as it works:** Installs two fail-open hooks in `~/.claude/settings.json` (previewed before adding and cleanly removed when toggled off) to feed medium/high findings back to Claude Code mid-turn. Claude Code only; for Codex, use **Send to Codex**.

---

## Build from source

Open Bot Police is a [Tauri](https://tauri.app) desktop shell in Rust (`src-tauri/`) wrapping a React UI (`frontend/`) and a PyInstaller-bundled Python/FastAPI engine (`backend/`).

### macOS

Requires Node.js 22+, [uv](https://docs.astral.sh/uv/) (installs Python 3.12), Rust, and Xcode Command Line Tools.

```sh
git clone https://github.com/stoyan-stoyanov/openbotpolice.git
cd openbotpolice
npm run setup           # install frontend packages and Python environment from lockfiles
npm run desktop:build   # freeze the Python engine, then build the desktop bundle
open "src-tauri/target/release/bundle/macos/Open Bot Police.app"
```

### Linux (experimental)

Tested on Ubuntu 22.04 and 24.04 (`~/.local/share/ai.morphologic.openbotpolice`).

```sh
sudo apt install build-essential curl file git pkg-config libssl-dev \
  libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev

git clone https://github.com/stoyan-stoyanov/openbotpolice.git
cd openbotpolice
npm run setup
npm run desktop:build
sudo apt install ./src-tauri/target/release/bundle/deb/*.deb
```

See Tauri's [Linux prerequisites](https://v2.tauri.app/start/prerequisites/#linux) for other distributions.

### Local development

```sh
npm run dev:fixture     # run in browser at http://127.0.0.1:5174 with a stand-in model (no API key needed)
npm run desktop:dev     # run the Tauri desktop app with hot reload
npm run check           # run ruff, pyright, eslint, tsc, prettier, pytest, and vitest
```

<details>
<summary><strong>Keyboard shortcuts</strong></summary>

| Shortcut (macOS) | Action |
|---|---|
| `⌘F` | Search projects, sessions, and issues |
| `⌘[` | Back |
| `⇧⌘H` | Overview |
| `⌘↩` | Send fix prompt to the agent |
| `⌘⌫` | Ignore issue |
| `⌘↑` / `⌘↓` | Previous or next issue (`←` `→` and `J` `K` also work) |
| `⌃⌘S` | Show or hide sidebar (`Ctrl+Shift+S` on Linux) |
| `⌘,` | Settings |

On Linux, `Ctrl` replaces `⌘`.

</details>

---

## Contributing & license

Bug reports, fixes, false-positive/missed-issue reports, and new coding-agent or model-provider adapters are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/architecture.md](docs/architecture.md), follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and report security issues privately via [SECURITY.md](SECURITY.md). See [CHANGELOG.md](CHANGELOG.md) for release notes.

Licensed under the [MIT License](LICENSE). Third-party dependency notices are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
