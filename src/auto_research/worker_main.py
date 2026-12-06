from __future__ import annotations

import signal

from .config import get_settings
from .research.engine import Engine


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="auto-research-worker")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    get_settings().ensure_dirs()
    engine = Engine(once=args.once)

    def _stop(signum, frame):
        engine.running = False

    try:
        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)
    except (ValueError, OSError):
        pass
    try:
        engine.run_forever()
    except RuntimeError as exc:
        print(f"worker cannot start: {exc}", flush=True)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
