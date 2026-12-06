"""Byte-order findings for a native N64 port (docs/PORTING.md, phase 4): the lines where game code reads, on a PC,
a different value than the console read.

The console is big-endian and a PC little-endian. Code that writes a value at one size and reads the same bytes at
another (one byte of a 4-byte int, two 2-byte fields read as one 4-byte value) behaves differently on a PC. The browser
build avoids it with big-endian slots (port/wasm/beslots.py); a native build has nothing that finds these spots, so
an instrumented build records them: its game code calls the recorder in consoles/n64/port_glue/byte_order.c next to
each store and load, the recorder keeps what the console's memory would hold for every byte written (and what size and
line wrote it), and a load whose bytes disagree with what the PC reads is a finding. A same-size copy-through is not
one, bytes converted from the ROM count as written at their converted size, and bytes nothing wrote match anything.

This module reads what the recorder writes, `build/byte-order/report.tsv` under the project: one finding per
reading line and size, with how often it happened, the frame it first did, and the lines that wrote the bytes.
The Porting tab shows the count as a button that opens the findings, and `brief` is the text an agent gets for one.
The instrumented build that writes the report is port/byte_order_build.py (Check byte order); the port-fix agents'
queue of the functions with findings is app/port_agents.py, which reads `pending` and `function_brief` here.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

LIMIT = 200  # findings the readiness report carries; the file keeps every one
_WRITER = re.compile(r"^(?P<file>.*):(?P<line>\d+)/(?P<size>\d+)$")


def report_file(root: Path) -> Path:
    return Path(root) / "build" / "byte-order" / "report.tsv"


def _place(text: str) -> tuple[str, int] | None:
    file, _, line = text.rpartition(":")
    return (file, int(line)) if file and line.isdigit() else None


def parse(text: str) -> list[dict]:
    """The recorder's report as findings, the most frequent first: {file, line, size, count, first_frame, writers}, a
    writer being {file, line, size} (the size it wrote the bytes at). Lines it can't read are skipped."""
    found = []
    for raw in (text or "").splitlines():
        if not raw or raw.startswith("#"):
            continue
        cols = raw.split("\t")
        place = _place(cols[0]) if len(cols) >= 4 else None
        if place is None or not all(c.isdigit() for c in cols[1:4]):
            continue
        writers = []
        for item in (cols[4].split(",") if len(cols) > 4 and cols[4] else []):
            match = _WRITER.match(item)
            if match:
                writers.append({"file": match["file"], "line": int(match["line"]), "size": int(match["size"])})
        found.append({"file": place[0], "line": place[1], "size": int(cols[1]), "count": int(cols[2]),
                      "first_frame": int(cols[3]), "writers": writers})
    return sorted(found, key=lambda f: (-f["count"], f["file"], f["line"]))


def counts(found: list[dict]) -> dict:
    return {"lines": len(found), "reads": sum(f["count"] for f in found)}


def summary(root: Path) -> dict | None:
    """The last recorded run (Port readiness): None before one ran. Never runs anything."""
    path = report_file(root)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    found = parse(text)
    return {**counts(found), "at": path.stat().st_mtime, "findings": found[:LIMIT], "truncated": max(0, len(found) - LIMIT)}


def brief(finding: dict) -> str:
    """What a port-fix agent is told about one finding."""
    where = f"{finding['file']}:{finding['line']}"
    wrote = ", ".join(f"{w['file']}:{w['line']} ({w['size']}-byte)" for w in finding["writers"]) or "(not recorded)"
    return (f"{where} reads {finding['size']} bytes {finding['count']} time(s), first in frame {finding['first_frame']}, "
            f"that were written at a different size by {wrote}. On the console (big-endian) and a PC (little-endian) the "
            "value differs. Make the read see what the console saw: read at the size the bytes were written, or "
            "reorder the bytes, and keep the console build as it is by putting the PC's version behind "
            "`#ifdef PORT` with the original under `#else`.")


def function_name(file: str) -> str | None:
    """The function a finding's file holds: the build gathers one file per function, `func_80012345.c`. None for a
    header or a unit with several functions' names (nothing to claim)."""
    name = Path(file).name
    return name[:-2] if name.endswith(".c") and name[:-2] else None


def fixed_file(root: Path) -> Path:
    return Path(root) / "build" / "byte-order" / "fixed.json"


def _fixed(root: Path) -> set[str]:
    """Functions an agent fixed since the last report was written: a new Check byte order (a newer report) starts over,
    since only a run can say whether the fix worked."""
    try:
        saved = json.loads(fixed_file(root).read_text(encoding="utf-8"))
        written = report_file(root).stat().st_mtime
    except (OSError, ValueError):
        return set()
    return set(saved.get("names", [])) if saved.get("at", 0) >= written else set()


def mark_fixed(root: Path, name: str) -> None:
    names = _fixed(root) | {name}
    path = fixed_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": time.time(), "names": sorted(names)}), encoding="utf-8")


def pending(root: Path) -> dict[str, list[dict]]:
    """{function: its findings} from the last report, for the functions no agent has fixed since: the port-fix queue's
    byte-order part. A finding is the reading line's; a writer's function isn't claimed for it."""
    try:
        text = report_file(root).read_text(encoding="utf-8")
    except OSError:
        return {}
    done = _fixed(root)
    found: dict[str, list[dict]] = {}
    for finding in parse(text):
        name = function_name(finding["file"])
        if name and name not in done:
            found.setdefault(name, []).append(finding)
    return found


def function_brief(root: Path, name: str) -> str:
    """What a port-fix agent is told about a function's findings: each reading line (numbered as in the function's own
    C) with the lines that wrote the bytes."""
    found = pending(root).get(name, [])
    if not found:
        return ""
    return ("The instrumented port read bytes here that another line wrote at a different size (a PC reads a different "
            "value than the console; line numbers are the C's own):\n" + "\n".join(f"- {brief(f)}" for f in found[:12]))
