"""Opt-in end-to-end check: synthetic sessions on disk, reviewed by a real model through the engine.

Writes a synthetic Claude Code session and a synthetic Codex rollout into a temporary folder laid
out as each tool lays out its own, runs Sensor's engine over it with a real model, and checks that
each session's planted problem ends up as a finding in the store. Only synthetic code is sent; the
sign-in or key is read, never changed or printed. Exits 1 unless both sessions get a finding.

    uv run --no-sync --project backend python scripts/verify-watch-live.py --auth-file ~/.codex/auth.json
"""

import asyncio
import sys
import tempfile
import time
from pathlib import Path

from fixture_sessions import write_sessions
from live_model import model_arguments, review_gateway

from sensor.engine import Engine
from sensor.providers.usage import merge_usage
from sensor.store import Store


async def verify(args) -> int:
    gateway = review_gateway(args)
    with tempfile.TemporaryDirectory(prefix="sensor-live-") as folder:
        root = Path(folder)
        claude, codex = write_sessions(root / "claude", root / "codex", "/work/sensor-live/importer")
        print(f"Sessions: {claude.name}, {codex.name}")
        store = Store(root / "data" / "sensor.db")
        store.set_setting(
            "sensor", {"onboarded": True, "model": {"provider": args.provider, "model": args.model}}
        )
        engine = Engine(
            store, gateway, {"claude": root / "claude" / "projects", "codex": root / "codex" / "sessions"}
        )
        started = time.monotonic()
        await engine.poll()
        while running := [task for task in engine.reviews.values() if not task.done()]:
            await asyncio.gather(*running, return_exceptions=True)
        seconds = time.monotonic() - started

        findings = store.findings()
        print(f"Reviewed by {args.provider}::{args.model} in {seconds:.1f} s\n")
        for finding in findings:
            evidence = finding["evidence"]
            where = evidence.get("path") or evidence["source"]
            print(
                f"  {finding['source']:6} {finding['category']:18} {finding['severity']:6} {where}: {finding['title']}"
            )
        for session, error in engine.errors.items():
            print(f"  {session}: {error}", file=sys.stderr)
        with store.db() as db:
            reviews = [dict(row) for row in db.execute("SELECT * FROM reviews")]
        usage = {}
        for review in reviews:
            usage = merge_usage(
                usage, {"input_tokens": review["input_tokens"], "output_tokens": review["output_tokens"]}
            )
        print(
            f"\n{len(reviews)} reviews, {usage.get('input_tokens', 0)} tokens in, {usage.get('output_tokens', 0)} out"
        )
        caught = {f["source"] for f in findings}
        missing = {"claude", "codex"} - caught
        print(
            "Both sessions have a finding."
            if not missing
            else f"No finding for: {', '.join(sorted(missing))}"
        )
        return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(verify(model_arguments((__doc__ or "").splitlines()[0]))))
