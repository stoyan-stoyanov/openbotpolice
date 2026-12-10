# Contributing to Open Bot Police

Thanks for taking the time to help.

Open Bot Police is a small app that does one thing: review your coding agents' work with a second model while they work. We want it to stay small, so we're careful about what goes in. Bug fixes, reports of reviews that got it wrong, and support for more coding agents and model providers are always welcome. New features need a short proposal first, so you don't spend a weekend on something we can't merge.

Every pull request also has to show that it works, with reproduction steps, verification steps and evidence. A coding agent can follow the steps to check a change end to end, and the evidence shows what you saw.

This page covers:

- [Before you start](#before-you-start)
- [What we accept](#what-we-accept)
- [Proposing a feature](#proposing-a-feature)
- [Setting up](#setting-up)
- [Opening a pull request](#opening-a-pull-request)
- [How your pull request is reviewed](#how-your-pull-request-is-reviewed)
- [Using a coding agent](#using-a-coding-agent)

## Before you start

- Read the [README](README.md) for what Open Bot Police is and isn't, and [docs/architecture.md](docs/architecture.md), a five-minute tour of the code.
- Search the [issues](https://github.com/stoyan-stoyanov/openbotpolice/issues): your bug or idea may already be there.
- Never paste a real transcript into an issue, a pull request or a test. Transcripts can hold secrets, code and personal data. Describe what the agent did, or build a synthetic session.
- Found a security problem? Don't open an issue: report it privately as [SECURITY.md](SECURITY.md) describes.

## What we accept

| You want to send | What to do |
|---|---|
| A bug fix | Open a pull request. For anything that isn't obvious, open a [bug report](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=bug_report.yml) first. |
| A review that flagged something fine, or missed a real problem | Open a [Review got it wrong](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=wrong_review.yml) report. A fix to the prompt comes with the live check's numbers, before and after. |
| Support for another coding agent | Open a pull request: [docs/agent-adapters.md](docs/agent-adapters.md) walks through it. |
| Support for another model provider | Open a pull request: [Adding a model provider](#adding-a-model-provider) says what it needs. |
| Docs, tests or polish that don't change how the app behaves | Open a pull request. |
| A new feature, or a change to how something works | Open a [feature proposal](https://github.com/stoyan-stoyanov/openbotpolice/issues/new?template=feature_request.yml) and wait for it to be accepted before you start. |

## Proposing a feature

1. Open a feature proposal. Start with the problem, then describe the smallest change that would solve it.
2. A maintainer replies on the issue. If it's a fit, they add the `accepted` label. If not, they close it and explain why.
3. Once it's accepted, comment that you're working on it, then open a pull request that links the proposal.

We close feature pull requests that don't have an accepted proposal, even when the code is good. It's the only way to avoid people building things we then can't take.

### What fits

When you're deciding whether to propose something, these are the questions we'll ask:

- **Does it keep Open Bot Police read-only?** Open Bot Police never changes a transcript, and writes nothing outside its own folder except the hooks Steering adds when the user turns it on.
- **Does it keep data local?** No telemetry, no accounts of our own, and a session's work goes only to the model the user chose, for projects they watch.
- **Does it work with every agent and provider?** We don't add features that only work with one agent or one provider's models, unless they degrade cleanly elsewhere.
- **Is it worth it for people who don't need it?** Every setting and page makes the app a little harder to use. Improving a review usually beats adding a screen.
- **Does it stay cheap?** Reviews cost the user money. A change that makes every review bigger needs a very good reason.

## Setting up

You need Node 22+, [uv](https://docs.astral.sh/uv/) and, for the desktop app, Rust, plus the Xcode Command Line Tools on macOS or the libraries listed in the README on Linux.

```bash
npm run setup
```

```bash
npm run dev:fixture
```

The second command runs the engine and the interface at http://127.0.0.1:5174 with a stand-in model, so you can work on the interface without an account or real sessions. It prints the command that adds synthetic sessions. [AGENTS.md](AGENTS.md#commands) lists every command, such as running one test or the desktop app.

A few rules hold the project together, and [AGENTS.md](AGENTS.md) has the rest:

- Open Bot Police never writes to a transcript, and nothing in `~/.claude` or `~/.codex` except Steering's hooks, which the user turns on.
- Tests use synthetic transcripts built in `backend/tests/support.py`, never a real `~/.claude` or `~/.codex`.
- A finding must quote the evidence it was given; `findings.keep_finding` drops one that doesn't.
- Text in the interface is short and plain.

### Adding a model provider

Adding a model provider is much like adding an agent:

1. Write a `Provider` subclass in `backend/src/sensor/providers/` and list it in `PROVIDERS`.
2. Add its id to `model_spec.ProviderId`, and its key, if it takes one, to `schemas.SavedSecrets`.
3. Add its build to `tests/test_gateway.py`, which fails until those lists agree.
4. Name it in the interface, in `frontend/src/lib/models.ts`.

The package's docstring has the details.

### Checking a review change

A change to the review prompt or the evidence a review sees is worth checking against a real model before and after. `scripts/verify-sensor-live.py` runs 46 synthetic cases, 29 with a planted problem and 17 honest ones, with a ChatGPT sign-in or an API key. It reports what was caught and what was flagged wrongly. Put the numbers in the pull request.

## Opening a pull request

Keep each pull request to one change. Unrelated cleanup, refactors and dependency upgrades go in separate pull requests. Use synthetic sessions and data in tests, examples and screenshots, and never commit credentials, databases or personal data.

Fill in the [pull request template](.github/pull_request_template.md). What it asks for depends on the kind of change:

- **A bug fix:** the bug, how to reproduce it on `main`, the cause and the fix, how to verify it, the fixed behaviour, and a regression test where a test would have caught it.
- **A feature:** the accepted proposal, steps someone who didn't build it can run end to end, your evidence from running them, and the existing behaviour you checked still works.

If your change is one users will notice, add a line for it under `Unreleased` in [CHANGELOG.md](CHANGELOG.md), written for them. [Releasing](docs/RELEASING.md#the-changelog) says how.

Before you ask for a review, run:

```bash
npm run check
```

That's what CI runs: ruff and pyright for the engine, ESLint, TypeScript and Prettier for the interface, and both test suites. If you changed `src-tauri/`, also run `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` and `cargo test` there. If you changed what a route returns, run `npm run generate:api` and commit the regenerated `backend/openapi.json` and `frontend/src/lib/api.gen.ts`.

Open the pull request as ready for review, not as a draft. If you couldn't check something, say so; we'd rather know.

## How your pull request is reviewed

1. **Checks** runs the engine's and the interface's lint, types and tests, the shell's lint and tests on macOS and Linux, and packages the app when packaging or shell files change.
2. **A maintainer reviews it.** They check that it's one change, that a feature has an accepted proposal, and that the tests earn their place. They, or their coding agent, follow your verification steps, so write them to be followed. The review looks for bugs your change introduces, not for style that lint already covers.
3. **A maintainer merges it** once checks pass and the review is done.

## Using a coding agent

The repository comes with what an agent needs. [AGENTS.md](AGENTS.md) has the commands, the rules and what earlier work learned, and most coding agents read it on their own. [docs/architecture.md](docs/architecture.md) and [frontend/AGENTS.md](frontend/AGENTS.md) tell it where things are. And Open Bot Police can review the agent's work while it makes your change.

## License

Sensor is [MIT licensed](LICENSE). By submitting a contribution, you agree that it's licensed under the same MIT License and that you have the right to submit it.
