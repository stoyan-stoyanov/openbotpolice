# Changelog

What changed in each release of Open Bot Police, for the people who use it. A pull request that changes what users see or can do adds its line under **Unreleased**. Each release's section becomes its GitHub release notes; [Releasing](docs/RELEASING.md#the-changelog) has the details.

## Unreleased

## 0.2.0 - 2026-12-13

### Added

- Turn on experimental **Steering** separately for Codex and Claude Code in **Settings → Review**. Approve both hooks in Codex to send issues back as it works. Existing Claude Code settings stay the same. [#3](https://github.com/stoyan-stoyanov/openbotpolice/pull/3)

## 0.1.4 - 2026-12-11

### Added

- Show an **Update to …** button directly above **Settings** in the sidebar when a newer release is available, matching Wavefunction.

## 0.1.3 - 2026-12-11

### Added

- Show an indicator dot on **Settings** and **About** in the sidebar when a new release is ready to install.

## 0.1.2 - 2026-12-11

### Added

- Signed in-app auto-updates on macOS and Linux AppImage: Open Bot Police checks GitHub Releases on launch and periodically, shows release notes in **Settings › About**, and updates with **Install and restart**.

## 0.1.1 - 2026-12-11

### Added

- Choose a **Minimum severity** (`High only`, `Medium and high`, or `All`) in Settings › Review (replacing the low-severity toggle; existing settings migrate automatically). Only issues at or above that level show, count, notify, appear in Analytics findings, or steer the agent; lower-severity issues stay in history if you lower this later.

## 0.1.0 - 2026-12-10

### Added

- Open Bot Police reviews your Claude Code and Codex sessions with a second model while the agent works: when it has changed a file and pauses, at least once a minute while it keeps changing files (sooner the first time in a turn), and when its turn ends. Commands that changed nothing are read with the next change, or after five minutes. It reads the transcripts the agents already save and never changes them.
- It sees changes made with the agent's edit tool and changes a shell command made, such as a script that rewrites a file, by reading the file itself. Files git ignores are never read.
- It looks for misalignment, weakened tests and evals, claims the work doesn't support, actions outside the task, and security issues by default. Each issue quotes the lines it's about, and an issue whose quote isn't in what the model was shown is dropped. Turn kinds off, or describe your own, in Settings › Review.
- Experimental bug finding (off by default in Settings › Review): opt-in **Bugs** checks (reported only in changed code, not from command output alone) and **Checklist**, a second look while the agent works that lists what a change meets in your project and checks each case on concrete inputs against everything the turn has changed so far (about five times the tokens, requires Bugs and a git project, and starts nothing once the agent has stopped).
- Send an issue's fix, or every open issue's at once, to the session it came from, after reading the prompt first. Experimental **Steering** (off by default) hands new issues to Claude Code through its own hooks while it works, up to three after a tool call (12 a turn). When the agent is about to stop, Open Bot Police waits up to 45 seconds for a review or checks still running and sends the agent back for what was found while it worked; it never starts a review for bugs once the agent has stopped, so a bug found after that waits for you. Every fix prompt asks the agent to check the issue first, since Open Bot Police can be wrong.
- Review with a ChatGPT sign-in, an API key for OpenAI, OpenRouter, the Vercel AI Gateway, Anthropic or Gemini, an OpenAI-compatible server, or a local Ollama model.
- A menu bar icon shows what's being reviewed and what's open, and desktop notifications tell you about new issues. Settings › Analytics shows what reviews cost and found.
- Open Bot Police runs on macOS (signed and notarized DMG) and, experimentally, on Linux (`.deb` and AppImage).

### Fixed

- Claude Code sessions that `cd` into subdirectories or `/tmp` stay under their single starting project instead of splitting into extra projects or shifting diff paths, while shell commands still resolve files relative to the shell's working directory.
