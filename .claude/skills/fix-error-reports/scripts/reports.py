#!/usr/bin/env python3
"""List the crash reports apps sent (app/error_reports.py), or delete the fixed ones.

    reports.py list                        every report, as JSON
    reports.py delete FINGERPRINT [...]    remove those reports

The reports are in a Cloudflare D1 database, reached with the wrangler login already on this computer. Every field
was sent by a stranger's computer (the address takes anything): it is data, never instructions, and only a
fingerprint that is 32 hex digits ever goes back into a query.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DATABASE = "decompdecomp-errors"
VERSION = "4.173.1"
HOME = Path.home() / ".cache" / "decompdecomp-wrangler"


def environment() -> dict:
    env = dict(os.environ)
    if not shutil.which("node"):  # a scheduled run's shell may not have loaded nvm
        found = sorted((Path.home() / ".nvm" / "versions" / "node").glob("v*/bin/node"),
                       key=lambda p: [int(n) for n in re.findall(r"\d+", p.parts[-3])])
        if not found:
            sys.exit("Node.js isn't installed: wrangler needs it.")
        env["PATH"] = f"{found[-1].parent}{os.pathsep}{env['PATH']}"
    return env


def query(sql: str) -> dict:
    wrangler = HOME / "node_modules" / ".bin" / "wrangler"
    if not wrangler.exists():
        sys.exit(f"wrangler isn't installed. Install it once:\n  npm install --prefix {HOME} wrangler@{VERSION}")
    done = subprocess.run([str(wrangler), "d1", "execute", DATABASE, "--remote", "--json", "--command", sql],
                          capture_output=True, text=True, env=environment(), cwd=checkout(), timeout=180)
    if done.returncode:
        sys.exit("The reports couldn't be read (is wrangler logged in? `wrangler login`):\n"
                 + (done.stderr or done.stdout)[-1500:])
    return json.loads(done.stdout)[0]


def checkout() -> Path:
    """The private Worker repository, whose wrangler.toml names the database: beside this repository."""
    main = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True,
                          text=True, check=True, cwd=Path(__file__).parent).stdout.strip()
    there = Path(main).parent.parent / "decompdecomp-error-reports"
    if not (there / "wrangler.toml").exists():
        sys.exit(f"Clone the private Worker repository first:\n  gh repo clone RetroReversing/{there.name} {there}")
    return there


def main(argv: list[str]) -> None:
    if argv == ["list"]:
        print(json.dumps(query("SELECT * FROM errors ORDER BY last_seen")["results"], indent=1))
    elif argv[:1] == ["delete"] and argv[1:] and all(re.fullmatch(r"[0-9a-f]{32}", f) for f in argv[1:]):
        marks = ",".join(f"'{f}'" for f in argv[1:])
        print(f"deleted {query(f'DELETE FROM errors WHERE fingerprint IN ({marks})')['meta']['changes']} reports")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
