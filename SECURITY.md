# Security

Open Bot Police reads coding agents' transcripts, which can hold secrets, and can start those agents with a prompt, so security problems matter here.

## Reporting a vulnerability

Please report it privately through GitHub: on this repository's **Security** tab, choose **Report a vulnerability**. Don't open a public issue. Include what an attacker needs, what they get, and the steps to reproduce it, with synthetic data rather than a real transcript.

The reply comes in the advisory, and the fix's advisory credits you unless you'd rather it didn't.

## What's in scope

- The engine's local API (`backend/src/sensor/main.py` and `routes/`): it should answer only local pages that hold the app's token, and refuse cross-site requests.
- Anything that sends a session's content somewhere other than the model the user chose, or for a project they don't watch.
- Starting an agent (`backend/src/sensor/handoff.py` and each adapter's `send` in `backend/src/sensor/agents/`) or the Steering hooks (`steer.py`) and the hook that waits in an open session (`wake.py`) in a way the user didn't ask for.
- The ChatGPT sign-in and saved keys (`backend/src/sensor/providers/chatgpt/`, `providers/api_keys.py`).

What a review model says about your code isn't a vulnerability in Open Bot Police, though a way to make Open Bot Police act on it is.

## What Open Bot Police writes outside its own folder

Only hooks, in the coding agents' own hooks files, and never a transcript.

- **The waiting hook, added without asking.** Sending a fix into a session you have open doesn't work without it, so once the first-run steps are done Open Bot Police adds `SessionStart` and `Stop` entries to `~/.claude/settings.json` for as long as it watches Claude Code. They run `wait.sh` from the app's data folder in the background of each open session. The hook asks the local engine whether a prompt was sent to that session (by you, or by Steering when you turned it on) and hands it to the agent, and notes in the app's data folder which of a session's hooks is the newest, so the older ones end; it does nothing else, and ends quietly when the app and its folder are gone. Stop watching Claude Code in **Settings → Sources** and exactly these entries are removed.
- **Steering's hooks, added when you turn Steering on** for an agent, and removed, exactly those, when you turn it off.
