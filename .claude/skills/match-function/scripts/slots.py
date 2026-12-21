"""The match-function sessions running on this machine, and a limit on them for a user who wants one.

There is no limit by default. There was one of four (seventeen matchers had taken an 18-core machine to a load of 85),
but the load was the repairs the matchers compiled, not the matching: eleven sessions queued behind four that mostly
waited for rustc. Matchers compile no Rust now, and the builds have a limit and a queue of their own (warm_repair.sh
claim). `setup.py slots` shows the sessions; `setup.py slots --limit N` sets a limit, and then a session that would be
one too many waits its turn, first come first served.

A slot is a session folder (/tmp/dd-HOLDER/ with `slot` or `connection.json` in it), so sessions made by older copies
of the scripts count too and `setup.py stop`, which removes the folder, frees it. A folder nothing has touched for
IDLE_SECONDS (its renewal writes to it every few minutes and every command of the session touches `heartbeat`) is an
abandoned session and holds no slot. Standard library only."""
import contextlib
import fcntl
import json
import os
import time
from pathlib import Path

DEFAULT_LIMIT = 0  # none
IDLE_SECONDS = 3 * 3600  # a session folder untouched this long was abandoned (its agent died without `stop`)
WAITER_SECONDS = 900  # a place in the queue is kept this long after its last try, so the same command again keeps it
POLL_SECONDS = 5
SAY_SECONDS = 30
BUSY = 75  # exit status of a start that is still waiting (EX_TEMPFAIL): run the same command again


def root():
    return Path(os.environ.get("DD_MATCHER_SLOTS_DIR") or Path.home() / ".cache" / "decomp-matchers")


def limit():
    """How many sessions may run at once: $DD_MATCHER_SLOTS, else the saved limit, else none. 0 is no limit."""
    for text in (os.environ.get("DD_MATCHER_SLOTS"), _read(root() / "limit")):
        if text and text.strip().isdigit():
            return int(text)
    return DEFAULT_LIMIT


def set_limit(count):
    root().mkdir(parents=True, exist_ok=True)
    (root() / "limit").write_text(f"{int(count)}\n")


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


@contextlib.contextmanager
def locked():
    """One process at a time decides who gets a slot: two starts never both take the last one."""
    root().mkdir(parents=True, exist_ok=True)
    with open(root() / "lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def touched(folder):
    """When the session last showed life: the newest change to the folder or anything directly in it."""
    newest = 0.0
    try:
        for path in (folder, *folder.iterdir()):
            with contextlib.suppress(OSError):
                newest = max(newest, path.stat().st_mtime)
    except OSError:
        pass
    return newest


def _made(folder):
    status = folder.stat()
    return getattr(status, "st_birthtime", status.st_ctime)  # Linux has no creation time: the last change stands in


def heartbeat(folder):
    """A command of the session ran: it is alive (called by every script through claimlost, and by the renewal)."""
    with contextlib.suppress(OSError, TypeError):
        if (Path(folder) / "connection.json").exists() or (Path(folder) / "slot").exists():
            (Path(folder) / "heartbeat").touch()


def sessions(tmp, now=None):
    """Every session folder under `tmp`, oldest first: holder, folder, idle seconds, whether it holds a slot, and what
    it works on."""
    now = now or time.time()
    found = []
    for folder in Path(tmp).glob("dd-*"):
        if not ((folder / "slot").exists() or (folder / "connection.json").exists()):
            continue  # a scratch folder that only shares the prefix (dd-skill, dd-NAME-boot)
        try:
            info = json.loads(_read(folder / "connection.json") or "{}")
        except ValueError:
            info = {}
        idle = max(0.0, now - touched(folder))
        found.append({"holder": folder.name.removeprefix("dd-"), "folder": folder, "idle": idle,
                      "counted": idle < IDLE_SECONDS, "slug": info.get("slug") or "",
                      "function": info.get("function") or "", "since": _made(folder)})
    return sorted(found, key=lambda session: session["since"])


def waiting(now=None):
    """The queue, first come first: (holder, since). A place nobody has tried for in WAITER_SECONDS is dropped."""
    now = now or time.time()
    queue = []
    for ticket in (root() / "waiting").glob("*"):
        try:
            since = float(_read(ticket) or 0)
            if now - ticket.stat().st_mtime > WAITER_SECONDS:
                ticket.unlink(missing_ok=True)
                continue
        except (OSError, ValueError):
            continue
        queue.append((since, ticket.name))
    return [(holder, since) for since, holder in sorted(queue)]


def _queue_up(holder):
    ticket = root() / "waiting" / holder
    ticket.parent.mkdir(parents=True, exist_ok=True)
    if ticket.exists():
        ticket.touch()  # still wanted: the place is kept
    else:
        ticket.write_text(repr(time.time()))


def leave_queue(holder):
    (root() / "waiting" / holder).unlink(missing_ok=True)


def try_take(holder, tmp, take):
    """Take a slot now if one is free and nobody queued earlier is owed it: `take()` makes the session folder, under
    the lock. Returns (taken, holders in the slots, how many wait ahead)."""
    with locked():
        cap = limit()
        _queue_up(holder)
        held = [session["holder"] for session in sessions(tmp) if session["counted"] and session["holder"] != holder]
        ahead = [name for name, _ in waiting()]
        ahead = ahead[:ahead.index(holder)]
        if cap and len(held) + len(ahead) >= cap:
            return False, held, len(ahead)
        take()
        leave_queue(holder)
        return True, held, 0


def acquire(holder, tmp, take, wait=90, say=print, sleep=time.sleep, clock=time.time):
    """A slot for `holder`, waiting up to `wait` seconds for one. False: still queued; the place is kept for the same
    command run again (an agent's command must return within its tool's time limit, so the wait is in pieces)."""
    deadline, said = clock() + wait, 0.0
    while True:
        taken, held, ahead = try_take(holder, tmp, take)
        if taken:
            return True
        if clock() - said >= SAY_SECONDS:
            said = clock()
            say(f"[slots] waiting for a matcher slot: {len(held)} of {limit()} in use on this machine "
                f"({', '.join(held)}){f', {ahead} ahead of you' if ahead else ', you are next'}")
        if clock() >= deadline:
            return False
        sleep(POLL_SECONDS)


def age(seconds):
    return f"{int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m" if seconds >= 3600 else f"{int(seconds // 60)}m"


def report(tmp, now=None):
    """What `setup.py slots` prints."""
    now = now or time.time()
    found = sessions(tmp, now)
    held = [session for session in found if session["counted"]]
    cap = limit()
    lines = [f"matcher slots: {len(held)} of {cap if cap else 'unlimited'} in use on this machine"
             + (f" ({len(held) - cap} over: started before the limit, or by older scripts)" if cap and len(held) > cap else "")]
    for session in found:
        what = "/".join(part for part in (session["slug"], session["function"]) if part) or "(no function)"
        state = f"last active {age(session['idle'])} ago" if session["counted"] else \
            f"abandoned? untouched for {age(session['idle'])}: holds no slot (`setup.py stop {session['holder']}` removes it)"
        lines.append(f"  {session['holder']:<24} {what:<44} started {age(now - session['since'])} ago, {state}")
    queue = waiting(now)
    for place, (holder, since) in enumerate(queue, 1):
        lines.append(f"  waiting {place}: {holder} (for {age(now - since)})")
    lines.append(f"limit: `setup.py slots --limit N` (0: none); now {cap}"
                 + (" from $DD_MATCHER_SLOTS" if (os.environ.get("DD_MATCHER_SLOTS") or "").strip().isdigit() else ""))
    return "\n".join(lines)
