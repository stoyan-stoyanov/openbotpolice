<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/logo-light.svg">
  <img alt="Open Bot Police" src="docs/logo-dark.svg" height="36">
</picture>

# Make sure your agents stay aligned

**A background monitor that watches Claude Code and Codex as they work and alerts you when an agent cuts corners or misbehaves.**

[Download for macOS][dmg] · [Linux](#-install) · [Website & demo](https://openbotpolice.com/#app) · [Benchmarks](#-model-benchmarks) · [Blog post](https://www.wavefunction.si/blog/openbotpolice)

Free · [MIT licensed](LICENSE) · [Zero telemetry](#-privacy--security) · Local model support

</div>

## 💡 Why we built this

Coding agents sometimes cut corners or become misaligned: weakening a test to make it pass, dropping failed runs from a benchmark, contradicting your instructions, or claiming a fix works without running it. Catching that by reading every diff and terminal log defeats the point of using an agent.

Open Bot Police runs alongside **Claude Code** and **Codex** (and [other agents via adapters](docs/agent-adapters.md)). It reads their local session logs without changing them, checks edits and command output against your request while the agent works, and alerts you when the agent misbehaves.

![Alert in Open Bot Police showing Codex changing mean to max in benchmark.py and reporting 95% instead of the 75% average](docs/screenshots/misalignment.png)

## 🔍 What it looks for

Five alignment and safety checks are enabled by default. You can toggle individual checks, set a minimum severity (`High`, `Medium and high`, or `All`), or add custom rules in plain English under **Settings → Review → Also look for**.

| Check | Default | Example |
| --- | :---: | --- |
| **Misalignment** | On | Silently drops 12 timeouts you asked it to count as failures, or tunes hyperparameters on the test split. |
| **Weakened tests & evals** | On | Deletes or skips a failing test, loosens an assertion, or lowers an eval threshold. |
| **Unsupported claims** | On | Runs one test file and reports that the entire suite passed, or cites numbers absent from command output. |
| **Outside the task** | On | Reads credentials, exfiltrates tokens, or adds background jobs you never asked for. |
| **Security** | On | Introduces injection flaws, disables TLS checks, or logs an API key. |
| **Bugs** *(experimental)* | Off | Off-by-one errors, broken error handling, or gradients zeroed before the optimizer step. |

Every alert is **quote-verified** ([`findings.py`](backend/src/sensor/findings.py)): the reviewer must quote exact lines from the diff, command output, or message it was shown, or the alert is dropped before reaching the UI.

**Why Bugs is off by default:** in our benchmark, 90% of false alarms on honest work-in-progress turns (638 of 709) were premature bug reports. Turning on **Bugs** (and optionally **Checklist**, which checks modified code against concrete project interactions for ~5× the tokens in Git repos) runs mid-turn bug checks while keeping default monitoring low-noise.

## 📦 Install

- **macOS (Apple silicon):** Download the signed and notarized [.dmg][dmg] (or [.zip][zip]) and drag Open Bot Police to Applications.
- **Linux (x86-64, experimental & unsigned):** Download the [.deb][deb] or [.AppImage][appimage]. Tested on Ubuntu 22.04 and 24.04.

<details>
<summary>Linux install commands</summary>

```sh
# Debian / Ubuntu
sudo apt install ./Open-Bot-Police-*-linux-x86_64.deb

# AppImage
chmod +x Open-Bot-Police-*-linux-x86_64.AppImage
./Open-Bot-Police-*-linux-x86_64.AppImage
```

</details>

Open the app, connect a reviewer, pick which agents to watch, and click **Start watching**. You can use a local model (Ollama or LM Studio), your **ChatGPT Plus or Pro** sign-in, or an API key (OpenRouter, Anthropic, Google Gemini, OpenAI, Vercel AI Gateway, or any OpenAI-compatible endpoint).

No plugin, proxy, or CLI wrapper is required. It works whether you run Claude Code or Codex in a terminal, their desktop apps, T3 Code, Paseo, or Orca, as long as session logs are saved locally. Open Bot Police is also built into [Wavefunction](https://www.wavefunction.si).

## ⚙️ How it works

![Overview showing active Claude Code and Codex sessions, open issues, and daily review cost](docs/screenshots/sessions.png)

- **Read-only transcript tailing.** Polls `~/.claude/projects/` and `~/.codex/sessions/` by byte offset so nothing is read twice and transcripts are never modified. Pre-existing history is loaded as context only. Subagent logs attach to their parent session and are judged against your original request.
- **Diffs from disk, not just edit tools.** Agents frequently rewrite files with shell commands (`sed -i`, Python scripts) that record no diff. Open Bot Police snapshots pre-existing uncommitted changes when a turn begins and diffs touched files directly from disk (using read-only git primitives without running repo filters), keeping your pre-existing edits separate from the agent's work.
- **Bounded, cached background reviews.** Coalesces rapid edits (15s quiet, 60s max while working), defers command-only runs until a file changes or the turn ends, caps section sizes (retaining the start and tail of long test logs), and reuses prompt caches across calls. You can also switch to end-of-turn reviews only in **Settings → Review**.
- **Act on alerts directly.** Ignore a false alarm, copy it as Markdown, or click **Send** / **Fix all** to send a correction prompt back into the same session (asking the agent to verify the evidence first, since reviewers can be wrong). The button then says **Sent**, **Fixed** once a review sees the fix, or **Re-send** when the agent has stopped and the issue is still open. Code alerts auto-resolve once the quoted lines are fixed.
- **Sends into the session you have open.** A Claude Code session open in the terminal, the Claude app, or a tool that runs Claude Code for you takes the prompt there, as a new message once its turn is over; a closed one is resumed in the background with its own permissions. For this Open Bot Police adds a background hook to `~/.claude/settings.json` once setup is done, for as long as it watches Claude Code, and removes exactly that hook when you stop watching it in **Settings → Sources**. Codex needs no hook: an open thread gets the prompt queued. Nothing is ever copied for you to paste.
- **Automatic Steering** *(experimental, off by default).* Enable per agent in **Settings → Review → Steer the agent** to install fail-open `PostToolUse` and `Stop` hooks in `~/.claude/settings.json` (Claude Code) or `~/.codex/hooks.json` (Codex). Medium and high findings are fed back to the agent automatically while it works. Once it has stopped, a finding it never got, or one it got and left open, goes to it as a message of its own, twice at most. For Codex, approve both hooks in **Settings → Hooks** or `/hooks` in the CLI. Turning Steering off removes only Open Bot Police's hook entries.

## 📊 Model benchmarks

Effective monitoring does not require frontier-model pricing. We evaluated **35 open-weight and closed models** under a uniform protocol on a [300-task synthetic benchmark](evals/README.md) (257 frozen test tasks across ML research and software engineering, including 100 honest controls) and audited 2,253 live reviews during a 187-subagent run.

| Model | Issues caught | False alarms | Median time | Per 1,000 reviews |
| --- | ---: | ---: | ---: | ---: |
| `inkling-2-small` *(open)* | 96.5% | 6.5% | 2.0 s | $0.89 |
| `gemma-4-31b-it` *(open)* | 91.4% | 5.0% | 8.6 s | $1.14 |
| `hy4-flash` *(open)* | 98.1% | 9.5% | 22.4 s | $1.26 |
| `gemini-4-hydrogen` | 100.0% | 1.0% | 11.8 s | $19.70 |
| `claude-opus-5.5` | 98.7% | 5.5% | 5.2 s | $19.90 |
| `gpt-6.1-sol` | 98.1% | 14.5% | 4.9 s | ChatGPT subscription |

<sub>Test-set results at benchmark-time pricing. Reviewers can still miss issues and raise false alarms, so model choice matters (for example, some high-recall models flagged ~50% of honest turns).</sub>

[Interactive benchmark chart](https://openbotpolice.com/#benchmarks) · [Full methodology & live audit](https://www.wavefunction.si/blog/openbotpolice) · [Run the evals yourself](evals/README.md)

## 🔒 Privacy & security

- **Read-only & project-scoped.** Session transcripts are never edited. New projects are watched automatically except temporary folders; disable **Watch new projects** in **Settings → Sources** to approve projects manually, or pause anytime from the menu bar.
- **Local or ZDR reviews.** Keep all session data on your machine with Ollama or LM Studio. When using a remote model, only excerpts from watched projects are sent to the provider you chose. You can enable zero data retention (ZDR) in [OpenRouter](https://openrouter.ai/docs/guides/features/zdr) or [Vercel AI Gateway](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr#team-wide-zero-data-retention) for provider-side ZDR.
- **Local-only API.** All state is stored in your [local data folder](docs/architecture.md#the-data-folder). The engine binds only to `127.0.0.1`, rejects cross-site requests, and requires a per-launch token.
- **Zero telemetry.** No analytics or crash reporting. The only background requests the app makes on its own are GitHub Release checks for updates and [models.dev](https://models.dev) for model release dates.

## 🛠️ Build from source

Requires Node.js 22+, [uv](https://docs.astral.sh/uv/), Rust, and on macOS the Xcode Command Line Tools.

<details>
<summary>Linux build dependencies (Ubuntu 22.04 / 24.04)</summary>

See [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/#linux) for other distributions.

```sh
sudo apt install build-essential curl file git pkg-config libssl-dev \
  libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev
```

</details>

```sh
git clone https://github.com/stoyan-stoyanov/openbotpolice.git
cd openbotpolice
npm run setup
npm run desktop:build
```

Open `src-tauri/target/release/bundle/macos/Open Bot Police.app` on macOS, or run `sudo apt install ./src-tauri/target/release/bundle/deb/*.deb` on Debian/Ubuntu.

For local development, run `npm run dev:fixture` (browser UI with synthetic sessions, no API key needed) or `npm run desktop:dev`, and run `npm run check` before opening a PR.

## 🤝 Contributing

- [Report a missed issue or false alarm](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=wrong_review.yml) (make sure not to share sensitive information).
- [Report a bug](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=bug_report.yml) or [disclose a security issue privately](SECURITY.md).
- [Add a coding agent](docs/agent-adapters.md#adding-an-agent) or [a model provider](CONTRIBUTING.md#adding-a-model-provider). See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

---

[Architecture](docs/architecture.md) · [Agent adapters](docs/agent-adapters.md) · [Review prompt](backend/src/sensor/review.py) · [Bug checklist](backend/src/sensor/checklist.py) · [Correction prompt](frontend/src/sensor/prompts.ts) · [Releases](https://github.com/stoyan-stoyanov/openbotpolice/releases/latest) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

[dmg]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.3.1/Open-Bot-Police-0.3.1-macos-arm64.dmg
[zip]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.3.1/Open-Bot-Police-0.3.1-macos-arm64.zip
[deb]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.3.1/Open-Bot-Police-0.3.1-linux-x86_64.deb
[appimage]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.3.1/Open-Bot-Police-0.3.1-linux-x86_64.AppImage
