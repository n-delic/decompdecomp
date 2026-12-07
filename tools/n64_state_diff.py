#!/usr/bin/env python3
"""The first frame, object and field where two state logs differ (port/state_log.py; Check state in the Porting tab
writes `console.json` and `port.json` in the project's build/state/ folder).

    python tools/n64_state_diff.py build/state/console.json build/state/port.json [--pointers] [--list N]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from decompnet.port import state_log  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("console")
    ap.add_argument("port")
    ap.add_argument("--pointers", action="store_true", help="compare pointer fields too (a port allocates elsewhere)")
    ap.add_argument("--list", type=int, default=10, help="differences to print (default 10)")
    args = ap.parse_args()
    regions, console = state_log.read(Path(args.console))
    _, port = state_log.read(Path(args.port))
    result = state_log.diff(regions, console, port, pointers=args.pointers)
    print(f"{result['frames']} frames compared, {result['differing_frames']} differ, {result['differences']} fields differ")
    for d in result["list"][:args.list]:
        print(" ", state_log.describe(d))
    return 1 if result["first"] else 0


if __name__ == "__main__":
    sys.exit(main())
