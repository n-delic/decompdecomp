#!/usr/bin/env python3
"""The machine's list of repairs waiting to be built: matchers add to it and go on, builders take from it.

A matcher used to build its own repair, so every matching session was also a Rust build, and the only way to keep the
machine usable was to hold back the matching. Matching is light (one judge at a time) and needs no queue; building Rust is
what loads the machine. So a matcher whose step can't be a JSON rule as rules are today (or that needs a change in the app)
writes down what it found and stops there, and a few builders work through the list.

    repair_queue.py add --project SLUG --function F --title "..." --report REPORT.md [--before A.c] [--after B.c]
                                           put a repair on the list; prints its id. REPORT.md: the symptom in the diff, what
                                           each edit did to the score, the compiler profile, why a JSON rule can't say it
    repair_queue.py list [--all]           what waits and who builds what (--all: finished ones too)
    repair_queue.py show ID                one request in full, with the paths of its C before and after
    repair_queue.py take BUILDER [ID]      the oldest waiting request (or ID), now BUILDER's; exits 75 when none waits
    repair_queue.py done ID --pr URL       built and merged
    repair_queue.py drop ID --why "..."    not to be built (a family has it already, the evidence was wrong)
    repair_queue.py back ID                put a request back for another builder

The list is kept in ~/.cache/decomp-repair-requests ($DECOMP_REPAIR_REQUESTS), so it outlives sessions and restarts; it
holds a game's C, so it never goes into a repository. A request taken more than a day ago whose builder never finished is
offered again. How many builds run at once is a separate limit: `warm_repair.sh limit`. Standard library only."""
import argparse
import contextlib
import fcntl
import json
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

TAKEN_SECONDS = 24 * 3600
NONE_WAITING = 75


def root():
    return Path(os.environ.get("DECOMP_REPAIR_REQUESTS") or Path.home() / ".cache" / "decomp-repair-requests")


@contextlib.contextmanager
def locked():
    """One process at a time changes the list: two builders never take one request."""
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / "lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def save(request):
    path = root() / request["id"] / "request.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(request, indent=2))
    os.replace(temporary, path)


def requests():
    """Every request, oldest first."""
    found = []
    for path in root().glob("*/request.json"):
        with contextlib.suppress(OSError, ValueError):
            found.append(json.loads(path.read_text()))
    return sorted(found, key=lambda request: (request["at"], request["id"]))


def get(name):
    for request in requests():
        if request["id"] == name:
            return request
    sys.exit(f"no repair request {name!r}; `repair_queue.py list --all` shows them")


def waits(request, now=None):
    now = now or time.time()
    return request["state"] == "waiting" or request["state"] == "taken" and now - request["taken"] > TAKEN_SECONDS


def add(args):
    report = Path(args.report).read_text().strip()
    if not report:
        sys.exit(f"{args.report} is empty: a builder starts from what it says")
    request = {"id": f"{int(time.time())}-{secrets.token_hex(2)}", "at": time.time(), "state": "waiting", "builder": "",
               "project": args.project, "function": args.function, "title": args.title}
    with locked():
        for other in requests():
            if other["state"] in ("waiting", "taken") and all(other[k] == request[k] for k in ("project", "function", "title")):
                print(f"{other['id']} already asks for this ({other['state']})")
                return 0
        folder = root() / request["id"]
        folder.mkdir(mode=0o700)
        (folder / "report.md").write_text(report + "\n")
        for name in ("before", "after"):
            if getattr(args, name):
                shutil.copyfile(getattr(args, name), folder / f"{name}.c")
        save(request)  # last: a request is listed once it is whole
    print(f"queued {request['id']}: {args.title}")
    return 0


def take(builder, name=""):
    with locked():
        ready = [request for request in requests() if waits(request) and name in ("", request["id"])]
        if not ready:
            print(f"{name} is not waiting" if name else "no repair request waits")
            return NONE_WAITING
        request = ready[0]
        request.update(state="taken", builder=builder, taken=time.time())
        save(request)
    return show(request)


def finish(name, state, **facts):
    with locked():
        request = get(name)
        request.update(state=state, finished=time.time(), **facts)
        save(request)
    print(f"{name}: {state}")
    return 0


def show(request):
    folder = root() / request["id"]
    print(line(request))
    print((folder / "report.md").read_text().rstrip())
    for name in ("before", "after"):
        if (folder / f"{name}.c").exists():
            print(f"{name}: {folder / f'{name}.c'}")
    return 0


def line(request, now=None):
    hours = ((now or time.time()) - request["at"]) / 3600
    state = {"taken": f"taken by {request['builder']}", "done": f"done {request.get('pr', '')}",
             "dropped": f"dropped: {request.get('why', '')}"}.get(request["state"], "waiting")
    if request["state"] == "taken" and waits(request, now):
        state += " over a day ago, offered again"
    return f"{request['id']}  {request['title']}  ({request['project']}/{request['function']}, {hours:.0f}h ago): {state}"


def report(everything=False):
    found = [request for request in requests() if everything or request["state"] in ("waiting", "taken")]
    waiting = sum(waits(request) for request in found)
    print(f"{waiting} repair request{'' if waiting == 1 else 's'} waiting, "
          f"{sum(r['state'] == 'taken' and not waits(r) for r in found)} being built")
    for request in found:
        print("  " + line(request))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("add")
    for name in ("project", "function", "title", "report"):
        new.add_argument(f"--{name}", required=True)
    new.add_argument("--before")
    new.add_argument("--after")
    commands.add_parser("list").add_argument("--all", action="store_true")
    taking = commands.add_parser("take")
    taking.add_argument("builder")
    taking.add_argument("id", nargs="?", default="")
    for name in ("show", "back", "done", "drop"):
        commands.add_parser(name).add_argument("id")
    commands.choices["done"].add_argument("--pr", required=True)
    commands.choices["drop"].add_argument("--why", required=True)
    args = parser.parse_args(argv)
    if args.command == "add":
        return add(args)
    if args.command == "list":
        return report(args.all)
    if args.command == "take":
        return take(args.builder, args.id)
    if args.command == "show":
        return show(get(args.id))
    if args.command == "done":
        return finish(args.id, "done", pr=args.pr)
    if args.command == "drop":
        return finish(args.id, "dropped", why=args.why)
    return finish(args.id, "waiting", builder="")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
