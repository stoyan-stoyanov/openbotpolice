# Changelog

What changed in each release of Open Bot Police, for the people who use it. A pull request that changes what users see or can do adds its line under **Unreleased**. Each release's section becomes its GitHub release notes; [Releasing](docs/RELEASING.md#the-changelog) has the details.

## Unreleased

### Fixed

- Open Bot Police no longer leaves a background script behind for every reply while the app is closed. Before, a long Claude Code session could gather hundreds of them and keep the computer busy. Those left from before end when you open the updated app. [#6](https://github.com/stoyan-stoyanov/openbotpolice/pull/6)

## 0.3.1 - 2026-12-17

### Fixed

- A message you send while the agent is working, in the Claude app or a tool that runs Claude Code for you, now counts as part of your request. Before, it was never read. [#5](https://github.com/stoyan-stoyanov/openbotpolice/pull/5)
- Your answer on a question card counts as your word, in Claude Code and in the Codex app. Before, something you chose on a card could be flagged as an action nobody asked for. [#5](https://github.com/stoyan-stoyanov/openbotpolice/pull/5)
- A command you allowed on a Claude Code permission card is reviewed as allowed by you. [#5](https://github.com/stoyan-stoyanov/openbotpolice/pull/5)
- A reply such as "yes, do it" is reviewed with the question it answers. Before, the review read only the reply. [#5](https://github.com/stoyan-stoyanov/openbotpolice/pull/5)
- Short messages such as "status?" no longer push your earlier instructions out of what a review reads, and what you added to a request stays with it in later turns. [#5](https://github.com/stoyan-stoyanov/openbotpolice/pull/5)

## 0.3.0 - 2026-12-16

### Added

- **Send** and **Fix all** go into the Claude Code session you have open, in the terminal, the Claude app or a tool that runs Claude Code for you, and the agent fixes it there with that session's own permissions. A prompt sent while the agent works waits for its turn to end. Sessions you open after updating take a prompt. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- An issue's button says **Sent** once its fix went to the agent, **Fixed** once a review sees the fix, and **Re-send** when the agent has stopped and the issue is still open. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- With **Steering** on, an issue the agent never got, or got and left open, goes to it by itself once it has stopped: as a message of its own, twice at most for one issue, and once for a risky action that only you can settle. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)

### Changed

- Open Bot Police now adds a background hook to `~/.claude/settings.json` by itself once setup is done, for as long as it watches Claude Code: sending into an open session needs it. Stop watching Claude Code in **Settings → Sources** to remove it. [SECURITY.md](SECURITY.md#what-open-bot-police-writes-outside-its-own-folder) says exactly what it adds. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- Nothing is copied for you to paste any more: **Copy fix prompt** is gone everywhere. A fix that can't be sent now says why (the session's folder is gone, the agent isn't installed), and one for a session that can't take it yet waits for it. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- Turning **Steering** on no longer asks before adding its hooks. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- **Send**, **Re-send** and **Fix all** send at the click. There is no prompt to confirm first. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- **Steering** is the first thing in **Settings → Review**. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- A project's page lists each session with its issues under it, and the **Overview** lists each session's open issues, so an issue opens at one click. Sessions no longer have a page of their own: **Fix all** is on each session in its project's page, with the category and time filters above the list. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)

### Fixed

- A fix sent to a closed Claude Code or Codex session can edit files when that session could. Before, the run ended without changing anything. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- An issue about code no longer shows as **Fixed** while that code is unchanged. A review that saw no change to the file could close it. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- A fix that Open Bot Police sent to the agent is no longer read as your request. Before, an agent that went back to your task after it could be flagged for doing more than the fix asked, and one that gave a reason for not making the fix was said to have refused you. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)
- A fix sent to a closed session now starts with a line that says it came from Open Bot Police, and whether you sent it or Steering did. [#4](https://github.com/stoyan-stoyanov/openbotpolice/pull/4)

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
