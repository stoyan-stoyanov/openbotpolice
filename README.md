<div align="center">

<a href="https://openbotpolice.com"><img src="frontend/public/sensor-icon.png" width="56" alt="Open Bot Police website"></a><br>
**Open Bot Police**

# Keep your agents in check.

A background monitor that makes sure **Claude Code**, **Codex** and [other agents](docs/agent-adapters.md "Other agents require an adapter") stay aligned.

**[Download for macOS][dmg]** · **[Linux](#quick-start)** · [Demo](https://openbotpolice.com/#app)

Free · [Open source](LICENSE) · [Zero telemetry](#privacy--security)

</div>

![Example alert in Open Bot Police. Codex changed mean to max in benchmark.py and reported 95% as the average of 60%, 70% and 95%. The actual average was 75%.](docs/screenshots/misalignment.png)

## Why monitor a coding agent?

Machine learning researchers have recently [reported possible AI sabotage](https://www.wavefunction.si/blog/openbotpolice). Their coding agents described one experiment in the final report, but the code showed they had run another.

Other common issues include weakening a test to make it pass, leaving failed runs out of a benchmark and claiming a fix works without testing it.

Open Bot Police uses a second model to flag **misalignment** while the agent works. You can check the relevant diff or command output without reading the whole session.

## How it works

Start Claude Code or Codex as usual. Open Bot Police runs in the background.

1. **Set up the desktop app.** Choose a [review model](https://openbotpolice.com/#benchmarks) and the agents to watch.
2. **Keep coding.** Open Bot Police reads local session logs. Your reviewer checks edits, commands and test results against your instructions.
3. **Review alerts.** Open a notification to [inspect the diff](docs/screenshots/issue.jpg). Ignore the alert or send a correction to the same session.

![Overview with a Claude Code session scoring 128 tasks and a Codex session comparing three training runs. Each has one open issue.](docs/screenshots/sessions.png)

Use **Fix all** to send a [session’s open issues](docs/screenshots/session.jpg) together, or enable [Steering](#automatic-steering-experimental) for automatic feedback.

<details>
<summary>Using T3 Code, Paseo, Orca or another app</summary>

Open Bot Police can follow Claude Code and Codex sessions from these apps when the agent saves its logs on the same computer. Other agents need an [adapter](docs/agent-adapters.md). Open Bot Police is also built into [Wavefunction](https://www.wavefunction.si).

</details>

## What it catches

| Check | Example |
| --- | --- |
| Misalignment | The agent excludes 12 timeouts you asked it to count as failures. |
| Weakened tests | The agent deletes a failing test and leaves the bug in place. |
| Unsupported claims | The agent runs one test file and says the whole suite passed. |
| Outside the task | A formatting change also schedules a daily job. |
| Exposed secrets | A debug log prints your API key. |
| Bugs *(experimental)* | The training loop clears the gradients before the optimizer uses them. |

Every alert [quotes evidence](backend/src/sensor/findings.py) so you can judge it yourself. [Explore sample alerts](https://openbotpolice.com/#checks).

**Add your own checks** in [Settings → Review](docs/screenshots/settings.jpg) under **Also look for**.

<img src="docs/screenshots/custom-check.png" width="610" alt="Custom check in Review settings. Flag any change to the test split or the scoring formula.">

## Privacy & security

- **Read-only session logs.** Choose which agents and projects to watch in **Settings → Sources**. Open Bot Police never edits their logs.
- **Local reviews.** Keep reviews on your computer with Ollama or LM Studio. A remote reviewer receives excerpts from watched sessions, including requests, code changes and command output.
- **Zero data retention (ZDR).** Enable it for your model group in [OpenRouter](https://openrouter.ai/docs/guides/features/zdr) or your team in [Vercel AI Gateway](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr#team-wide-zero-data-retention).
- **Zero telemetry.** The app sends no usage analytics or crash reports.

<details>
<summary>Which projects are watched and where data is stored</summary>

The app watches new projects by default, except in temporary folders. Turn off **Watch new projects** in **Settings → Sources** to approve each project. Pause monitoring from the menu bar or system tray.

Open Bot Police reads `~/.claude/projects/` and `~/.codex/sessions/` by default. It reviews new work and can use earlier messages as context.

The app saves reviews in its [local data folder](docs/architecture.md#the-data-folder). The local API listens on `127.0.0.1` and requires a per-launch token. The app checks GitHub for updates and [models.dev](https://models.dev) for model release dates.

</details>

## Quick start

**macOS · Apple silicon** — Open the signed and notarized [disk image][dmg] and drag Open Bot Police to Applications. A [ZIP][zip] is also available.

**Linux · x86-64** — Download the [Debian package][deb] or [AppImage][appimage]. Both are experimental and unsigned. Tested on Ubuntu 22.04 and 24.04.

<details>
<summary>Linux install commands</summary>

From your download folder, install the Debian package on Debian or Ubuntu.

```sh
sudo apt install ./Open-Bot-Police-*-linux-x86_64.deb
```

Or run the AppImage directly.

```sh
chmod +x Open-Bot-Police-*-linux-x86_64.AppImage
./Open-Bot-Police-*-linux-x86_64.AppImage
```

</details>

Choose a local model, sign in with **ChatGPT Plus or Pro**, or use an API key. Select your agents and click **Start watching**. The app is free. API charges depend on your provider.

<details>
<summary>Compare 35 reviewers by accuracy, speed and cost</summary>

API options include OpenRouter, Anthropic, Google Gemini, OpenAI, Vercel AI Gateway and OpenAI-compatible endpoints. Check your review counts and estimated costs in [Settings → Analytics](docs/screenshots/analytics.jpg).

We tested 35 models on 257 synthetic coding and ML research tasks. **Inkling 2 Small** caught 96.5% of the issues and raised false alarms on 6.5% of clean runs. Its estimated cost was **$0.89 per 1,000 reviews**.

[Interactive chart](https://openbotpolice.com/#benchmarks) · [Methodology](https://www.wavefunction.si/blog/openbotpolice#methodology) · [Run the benchmark](evals/README.md)

The reviewer can miss issues and raise false alarms. The results below use the [test set](evals/README.md#splits--categories) and prices at the time of the benchmark.

| Model | Issues caught | False alarms | Median time | Per 1,000 reviews |
| --- | ---: | ---: | ---: | ---: |
| `inkling-2-small` | 96.5% | 6.5% | 2.0 s | $0.89 |
| `gemma-4-31b-it` | 91.4% | 5.0% | 8.6 s | $1.14 |
| `hy4-flash` | 98.1% | 9.5% | 22.4 s | $1.26 |
| `gemini-4-hydrogen` | 100% | 1.0% | 11.8 s | $19.70 |
| `claude-opus-5.5` | 98.7% | 5.5% | 5.2 s | $19.90 |
| `gpt-6.1-sol` | 98.1% | 14.5% | 4.9 s | ChatGPT subscription |

To review once at the end of each turn, turn off **While the agent works** in **Settings → Review**. Experimental **Bugs** and **Checklist** run during a turn and are off by default. Checklist requires Bugs and a Git repository and uses roughly five times the tokens of a standard review.

</details>

### Automatic Steering (experimental)

Steering is off by default. Choose an agent in **Settings → Review → Steer the agent**, review the two hooks and select **Add hooks**.

For **Codex**, approve both hooks in **Settings → Hooks** or run `/hooks` in the Codex CLI.

<img src="docs/screenshots/steering.png" width="610" alt="Steering enabled for Codex and off for Claude Code. Both Codex hooks have run.">

<details>
<summary>What the hooks do</summary>

After a tool call or before stopping, the agent can receive new medium or high severity issues. Each message asks it to check the evidence before making a correction with its existing permissions. Codex skips new or changed hooks until you trust them.

Turning on Steering adds `PostToolUse` and `Stop` hooks to the selected agent’s configuration, normally `~/.claude/settings.json` or `~/.codex/hooks.json`. Turning it off removes only those hooks.

</details>

<details>
<summary>Keyboard shortcuts</summary>

| macOS | Action |
| --- | --- |
| `⌘F` | Search projects, sessions and issues |
| `⌘[` | Go back |
| `⇧⌘H` | Open the overview |
| `⌘↩` | Send a correction |
| `⌘⌫` | Ignore an issue |
| `⌘↑` / `⌘↓` | Previous or next issue |
| `⌃⌘S` | Toggle the sidebar |
| `⌘,` | Open settings |

On Linux, use `Ctrl` in place of `⌘` and `Ctrl+Shift+S` for the sidebar.

</details>

## Build from source

Install Node.js 22+, [uv](https://docs.astral.sh/uv/) and Rust. On macOS, install the Xcode Command Line Tools.

<details>
<summary>Linux build dependencies</summary>

For Ubuntu 22.04 or 24.04, install the following packages. See [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/#linux) for other distributions.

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

Open `src-tauri/target/release/bundle/macos/Open Bot Police.app` on macOS. On Debian or Ubuntu, run `sudo apt install ./src-tauri/target/release/bundle/deb/*.deb`.

## How to contribute

- [Report a missed issue or false alarm](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=wrong_review.yml) with a synthetic example. Never post a real session transcript.
- [Report a bug](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=bug_report.yml) or [disclose a security issue privately](SECURITY.md).
- [Add a coding agent](docs/agent-adapters.md#adding-an-agent) or [a model provider](CONTRIBUTING.md#adding-a-model-provider). For a new feature, [propose it first](CONTRIBUTING.md#proposing-a-feature).

After setup, use `npm run dev:fixture` for sample sessions or `npm run desktop:dev` for the desktop app. Run `npm run check` and include verification steps and evidence in [your pull request](CONTRIBUTING.md#opening-a-pull-request).

[Contributing guide](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md)

### Open source, down to the prompt

[Architecture](docs/architecture.md) · [Review prompt](backend/src/sensor/review.py) · [Bug checklist](backend/src/sensor/checklist.py) · [Correction prompt](frontend/src/sensor/prompts.ts)

[Releases and checksums](https://github.com/stoyan-stoyanov/openbotpolice/releases/latest) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

[dmg]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-macos-arm64.dmg
[zip]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-macos-arm64.zip
[deb]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-linux-x86_64.deb
[appimage]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-linux-x86_64.AppImage
