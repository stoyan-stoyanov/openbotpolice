# Security

Open Bot Police reads coding agents' transcripts, which can hold secrets, and can start those agents with a prompt, so security problems matter here.

## Reporting a vulnerability

Please report it privately through GitHub: on this repository's **Security** tab, choose **Report a vulnerability**. Don't open a public issue. Include what an attacker needs, what they get, and the steps to reproduce it, with synthetic data rather than a real transcript.

The reply comes in the advisory, and the fix's advisory credits you unless you'd rather it didn't.

## What's in scope

- The engine's local API (`backend/src/sensor/main.py` and `routes/`): it should answer only local pages that hold the app's token, and refuse cross-site requests.
- Anything that sends a session's content somewhere other than the model the user chose, or for a project they don't watch.
- Starting an agent (`backend/src/sensor/handoff.py` and each adapter's `send` in `backend/src/sensor/agents/`) or the Steering hooks (`steer.py`) in a way the user didn't ask for.
- The ChatGPT sign-in and saved keys (`backend/src/sensor/providers/chatgpt/`, `providers/api_keys.py`).

What a review model says about your code isn't a vulnerability in Open Bot Police, though a way to make Open Bot Police act on it is.
