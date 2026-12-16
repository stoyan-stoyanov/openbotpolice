"""The engine the desktop app starts: `SENSOR_TOKEN=T sensor-backend --port N --data-dir D`."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path


def _parent_is_alive(parent_pid: int) -> bool:
    if parent_pid <= 1:
        return False
    try:
        os.kill(parent_pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_for_exit(parent_pid: int) -> bool:
    """Blocks until the process exits, woken by the system rather than by asking it twice a
    second: a kqueue on macOS, a pidfd on Linux. False where neither is there."""
    import select

    if sys.platform == "darwin":
        queue = select.kqueue()
        try:
            event = select.kevent(
                parent_pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT
            )
            queue.control([event], 0)
        except OSError:
            queue.close()
            return False
        while not queue.control(None, 1, None):
            pass
        queue.close()
        return True
    if sys.platform == "linux":
        try:
            descriptor = os.pidfd_open(parent_pid)
        except OSError:
            return False
        select.select([descriptor], [], [])
        os.close(descriptor)
        return True
    return False


def _watch_parent(parent_pid: int) -> None:
    """Stop with the app, even when it was killed and couldn't say so."""
    if _parent_is_alive(parent_pid) and not _wait_for_exit(parent_pid):
        while _parent_is_alive(parent_pid) and os.getppid() != 1:
            time.sleep(2)
    os.kill(os.getpid(), signal.SIGTERM)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sensor's local engine")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    # The desktop app passes it in SENSOR_TOKEN: arguments are visible to every user of the computer.
    # Taken out of the environment, so nothing the engine starts inherits it.
    parser.add_argument("--token", default=os.environ.pop("SENSOR_TOKEN", None))
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--log-level", default="warning")
    # A stand-in review model, for checking the app with no account. Debug builds only pass it.
    parser.add_argument("--fixture", action="store_true")
    args = parser.parse_args()
    if not args.token:
        parser.error("set SENSOR_TOKEN or pass --token")
    args.data_dir.mkdir(parents=True, exist_ok=True)
    if args.parent_pid is not None:
        threading.Thread(target=_watch_parent, args=(args.parent_pid,), daemon=True).start()

    import uvicorn

    from sensor.main import create_app

    models = None
    if args.fixture:
        from sensor.fixture import FixtureGateway

        models = FixtureGateway()
    # The fixture's run is nobody's own: it leaves the agents' hooks files alone.
    app = create_app(args.data_dir, token=args.token, models=models, port=args.port, install=not args.fixture)
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        access_log=False,
        timeout_graceful_shutdown=1,
    )


if __name__ == "__main__":
    main()
