# Releasing Open Bot Police

Pushing a version tag (`v0.1.0`) on `main` triggers `.github/workflows/release.yml`, which builds, signs, and notarizes the macOS app (`Open-Bot-Police-<version>-macos-arm64.dmg`, `.zip`, third-party notices, and `SHA256SUMS`), opens a **draft** GitHub Release with notes from `CHANGELOG.md`, and attaches experimental x86-64 Linux downloads (`.deb`, `.AppImage`, notices, and `SHA256SUMS-linux`). Publishing the draft ships the release.

## GitHub Actions secrets

Configure these repository secrets in **Settings › Secrets and variables › Actions** before tagging a release:

| Secret | Purpose |
|---|---|
| `APPLE_CERTIFICATE` | Base64-encoded Developer ID Application `.p12` certificate |
| `APPLE_CERTIFICATE_PASSWORD` | Password for `APPLE_CERTIFICATE` |
| `APPLE_API_KEY` | Contents of the App Store Connect API `.p8` key for notarization |
| `APPLE_API_KEY_ID` | Key ID for `APPLE_API_KEY` |
| `APPLE_API_ISSUER` | Issuer UUID for `APPLE_API_KEY` |
| `TAURI_SIGNING_PRIVATE_KEY` | Optional: Tauri minisign updater private key (for `.app.tar.gz` and `latest.json`) |
| `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | Optional: password for `TAURI_SIGNING_PRIVATE_KEY` |

## Before a release

Check the commit you will tag on `main`. None of these checks touch your own app data.

| Check | How | What it proves |
|---|---|---|
| Checks | The commit's **Checks** run on GitHub passed (`all-checks` green) | Lint, types, OpenAPI freshness, tests, desktop shell checks on macOS and Linux, and ad-hoc macOS packaging |
| The review, with a real model | `uv run --no-sync --project backend python scripts/verify-sensor-live.py --auth-file ~/.codex/auth.json` | Synthetic turns with a planted problem are caught, and honest ones aren't flagged |
| Watching, with a real model | `uv run --no-sync --project backend python scripts/verify-watch-live.py --auth-file ~/.codex/auth.json` | A synthetic Claude Code session and Codex rollout on disk each end up as a finding, through the engine itself |
| The app | `npm run desktop:build`, then open `"src-tauri/target/release/bundle/macos/Open Bot Police.app"` | The engine starts in the bundle. Check the list below by hand |

In the app, by hand:

1. Onboarding: pick a model and the agents to watch.
2. Start a Claude Code session and a Codex session that make a change. Each is reviewed, and a planted problem shows up as an issue with its evidence.
3. Send an issue's fix to the session, and Fix all on a session with several.
4. The menu bar icon shows what's being reviewed. Turn **Show in the menu bar** off and on in Settings › General, then click **Pause watching**: it pauses once.
5. A new issue shows a desktop notification, and clicking it opens the issue.
6. On macOS 26: the search field and sidebar button sit in the toolbar's glass, and resizing the window shows no strip of glass.
7. Settings › About shows the new version.

## Release

1. Choose the version (see [Version numbers](#version-numbers)), set it everywhere it's recorded, and open a pull request with the change:

   ```sh
   node scripts/version.mjs 0.1.0
   ```

   It sets the version across the nine files that record it (`package.json`, `frontend/package.json`, `frontend/package-lock.json`, `src-tauri/tauri.conf.json`, `src-tauri/Cargo.toml`, `src-tauri/Cargo.lock`, `backend/pyproject.toml`, `backend/uv.lock`, `backend/src/sensor/__init__.py`) and dates the `Unreleased` section of [CHANGELOG.md](../CHANGELOG.md). It refuses when `Unreleased` is empty.

2. Once merged to `main` and **Checks** is green, tag the merged commit and push the tag:

   ```sh
   git tag v0.1.0 && git push origin v0.1.0
   ```

3. Wait for the **Release** workflow to finish (`macos`, `linux`, and `attach-linux`), verify the draft GitHub Release and its attached DMG/ZIP/Linux files, and publish the draft.

## The changelog

[CHANGELOG.md](../CHANGELOG.md) is written for people who use the app, not for reviewers. A pull request that changes what users see or can do adds one line under `## Unreleased`. The line goes in the group that fits (`Added`, `Changed`, `Fixed`, `Removed` or `Security`) and ends with a link to the pull request. Say what changed for the user, not what changed in the code. Tests, refactors, CI, docs and dependency updates get no line.

A release's section becomes its GitHub release notes.

## Version numbers

Before 1.0, a release that adds or changes behaviour raises the minor version (0.2.0); one with only fixes raises the patch (0.1.1).
