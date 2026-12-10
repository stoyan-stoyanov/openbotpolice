<!--
Thanks for the pull request. Fill in the section for your kind of change and delete the others.
What each part needs: https://github.com/stoyan-stoyanov/openbotpolice/blob/main/CONTRIBUTING.md#opening-a-pull-request
-->

## Bug fix

Fixes #

**The bug:**
<!-- What goes wrong, and who it affects. -->

**How to reproduce it on `main`:**
<!-- Steps, ideally with `npm run dev:fixture` and synthetic sessions. -->

1.

**The cause and the fix:**
<!-- What was wrong in the code, and what you changed. -->

**How to verify the fix:**
<!-- Steps a reviewer or a coding agent can follow to confirm the bug is gone. -->

1.

**The fixed behaviour:**
<!-- A screenshot, recording, logs or command output showing it working now. -->

## Feature

Accepted proposal: #

**What it does:**
<!-- What the user can now do or see. -->

**How to verify it:**
<!-- Steps someone who didn't build it, or a coding agent, can run end to end, with the expected result at each step. -->

1.

**Evidence:**
<!-- What you ran and what you saw: screenshots, a recording, logs or test output. -->

**No regressions:**
<!-- The existing behaviour around your change that you checked still works. -->

## A new coding agent or model provider

<!-- docs/agent-adapters.md or CONTRIBUTING's steps. Say which versions of the agent you read sessions from, and what you ran end to end. -->

## Small change

<!-- Docs, tests, refactors or polish that don't change how the app behaves. -->

**What changed and why:**

## Checks

- [ ] `npm run check` passes, and for `src-tauri/` changes `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` and `cargo test` too
- [ ] Tests, examples and screenshots use synthetic sessions only, never a real transcript
- [ ] A change to the review prompt or the evidence a review sees has its `scripts/verify-sensor-live.py` numbers, before and after, above
- [ ] A change users will notice has its line under `Unreleased` in `CHANGELOG.md`
- [ ] It works on macOS and Linux, or the description says what's missing on one
- [ ] Anything I couldn't verify is listed above
