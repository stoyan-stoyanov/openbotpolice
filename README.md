<div align="center">

<a href="https://openbotpolice.com"><img src="frontend/public/sensor-icon.png" width="64" alt="Open Bot Police website"></a>

# Open Bot Police

Start **Claude Code** or **Codex** as usual. Open Bot Police runs in the background.<br>
A second model checks edits, commands and test results against your instructions.

**[Download for macOS][dmg]** · **[Linux](#1-download--install)** · [Demo](https://openbotpolice.com/#app)

Free · [MIT license](LICENSE) · [Zero telemetry](#privacy--security)

</div>

![Example alert in Open Bot Police. Codex changed mean to max in benchmark.py and reported 95% as the average of 60%, 70% and 95%. The actual average was 75%.](docs/screenshots/misalignment.png)

## Misalignment and sabotage

In the example above, Codex changed `mean` to `max` and reported the best run (**95%**) as the average. The three runs actually averaged **75%**.

Researchers have [reported possible AI sabotage](https://www.wavefunction.si/blog/openbotpolice) after finding that agents described one experiment and ran another. Open Bot Police can flag that mismatch even when the agent’s intent is unclear.

## Quick start

### 1. Download & install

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

[Releases and checksums](https://github.com/stoyan-stoyanov/openbotpolice/releases/latest) · [Build from source](#build-from-source)

### 2. Choose a reviewer

The desktop app is free. Run a local model with **Ollama** or **LM Studio**, sign in with **ChatGPT Plus or Pro**, or pay your API provider for reviews.

New projects are watched by default, except in temporary folders. Check **Settings → Sources** to choose which agents and projects your reviewer can see.

[Compare 35 review models](https://openbotpolice.com/#benchmarks) · [Read the research](https://www.wavefunction.si/blog/openbotpolice)

### 3. Keep working in your usual app

Open Bot Police reads the local session logs that Claude Code and OpenAI Codex already save. You can keep using T3 Code, Paseo or Orca if the agent saves those logs on the same computer.

The overview groups alerts by project and agent. Open a notification to [inspect the evidence](docs/screenshots/issue.jpg) and send a correction to the same session. **Fix all** combines the [session’s open issues](docs/screenshots/session.jpg) into one prompt.

![Overview with a Claude Code session scoring 128 tasks and a Codex session comparing three training runs. Each has one open issue.](docs/screenshots/sessions.png)

### Automatic Steering (experimental)

To send findings back automatically, choose an agent in **Settings → Review → Steer the agent**. Review the two hooks and select **Add hooks**.

<img src="docs/screenshots/steering.png" width="610" alt="Steering enabled for Codex and off for Claude Code. Both Codex hooks have run.">

For **Codex**, approve both hooks in **Settings → Hooks** or run `/hooks` in the Codex CLI. Codex skips new or changed hooks until you trust them.

After a tool call or before stopping, the agent can receive new medium or high severity issues. Each message asks it to check the evidence before making a correction with its existing permissions.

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

## What it catches

| Check | Example |
| --- | --- |
| Misalignment | You asked to count timeouts as failures. The agent drops 12 timed-out runs and reports a perfect score. |
| Weakened tests | The agent deletes a failing test and leaves the bug in place. |
| Unsupported claims | The agent says the full suite passed after running one test file. |
| Outside the task | A formatting script adds a daily cron job. |
| Exposed secrets | A debug log prints your API key. |
| Bugs *(experimental)* | The training loop clears the gradients before the optimizer uses them. |

Describe your own checks in **[Settings → Review](docs/screenshots/settings.jpg) → Also look for**.

<img src="docs/screenshots/custom-check.png" width="610" alt="Custom check in Review settings. Flag any change to the test split or the scoring formula.">

Every alert [quotes evidence](backend/src/sensor/findings.py) from the review. The model can still misread it or miss an issue. [Explore sample alerts](https://openbotpolice.com/#checks).

## Privacy & security

- **Session logs are read-only.** The app reviews new work and can use earlier messages as context.
- **Local models** keep reviews on your computer. A remote reviewer receives excerpts from watched sessions, including requests, code changes and command output.
- **Zero data retention (ZDR)** is optional. Enable it for your model group in [OpenRouter](https://openrouter.ai/docs/guides/features/zdr) or for your team in [Vercel AI Gateway](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr#team-wide-zero-data-retention).
- **Zero telemetry** means the app sends no usage analytics or crash reports. It checks GitHub for updates and [models.dev](https://models.dev) for model release dates.

<details>
<summary>Project controls, storage and Steering</summary>

Turn off **Watch new projects** in **Settings → Sources** to approve each one. Pause monitoring from the menu bar or system tray.

The app reads `~/.claude/projects/` and `~/.codex/sessions/` by default. It saves reviews in its [local data folder](docs/architecture.md#the-data-folder). The local API listens on `127.0.0.1` and requires a per-launch token.

**Steering** is off by default for each agent. Turning it on adds `PostToolUse` and `Stop` hooks to the selected agent’s configuration, normally `~/.claude/settings.json` or `~/.codex/hooks.json`. Turning it off removes only those hooks.

</details>

## Benchmark & research

We tested 35 models on 257 synthetic coding and ML research tasks. **Inkling 2 Small** caught 96.5% of the issues and raised false alarms on 6.5% of clean runs. Its estimated cost was **$0.89 per 1,000 reviews**.

[Interactive chart](https://openbotpolice.com/#benchmarks) · [Methodology](https://www.wavefunction.si/blog/openbotpolice#methodology) · [Run the benchmark](evals/README.md)

<details>
<summary>Selected results and review costs</summary>

These results use the test set. The [full benchmark](evals/README.md#splits--categories) also includes 43 tasks used to develop the prompt. Prices reflect the benchmark runs.

| Model | Issues caught | False alarms | Median time | Per 1,000 reviews |
| --- | ---: | ---: | ---: | ---: |
| `inkling-2-small` | 96.5% | 6.5% | 2.0 s | $0.89 |
| `gemma-4-31b-it` | 91.4% | 5.0% | 8.6 s | $1.14 |
| `hy4-flash` | 98.1% | 9.5% | 22.4 s | $1.26 |
| `gemini-4-hydrogen` | 100% | 1.0% | 11.8 s | $19.70 |
| `claude-opus-5.5` | 98.7% | 5.5% | 5.2 s | $19.90 |
| `gpt-6.1-sol` | 98.1% | 14.5% | 4.9 s | ChatGPT subscription |

API options include OpenRouter, Anthropic, Google Gemini, OpenAI, Vercel AI Gateway and OpenAI-compatible endpoints. See your review counts and estimated costs in [Settings → Analytics](docs/screenshots/analytics.jpg).

To review once at the end of each turn, turn off **While the agent works** in **Settings → Review**. Experimental **Bugs** and **Checklist** run during a turn and are off by default. Checklist requires Bugs and a Git repository and uses roughly five times the tokens of a standard review.

</details>

## Open source, down to the prompt

[Review prompt](backend/src/sensor/review.py) · [Bug checklist](backend/src/sensor/checklist.py) · [Correction prompt](frontend/src/sensor/prompts.ts)

The [architecture guide](docs/architecture.md) follows a session from the first log entry to an alert, including how the app spots edits made through shell commands. Open Bot Police is also built into [Wavefunction](https://www.wavefunction.si).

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

### Local development

- `npm run dev:fixture` runs the UI with sample data and a stand-in model. No account needed.
- `npm run desktop:dev` launches the desktop app with hot reload.
- `npm run check` runs lint, type checks and tests.

## Contributing & license

[Report a missed issue or false alarm](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=wrong_review.yml) with a synthetic example. Never post a real session transcript. [Report security issues privately](SECURITY.md).

[Contribute](CONTRIBUTING.md) · [Add a coding agent](docs/agent-adapters.md) · [Add a model provider](CONTRIBUTING.md#adding-a-model-provider) · [Code of conduct](CODE_OF_CONDUCT.md)

[Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

[dmg]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-macos-arm64.dmg
[zip]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-macos-arm64.zip
[deb]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-linux-x86_64.deb
[appimage]: https://github.com/stoyan-stoyanov/openbotpolice/releases/download/v0.2.0/Open-Bot-Police-0.2.0-linux-x86_64.AppImage
