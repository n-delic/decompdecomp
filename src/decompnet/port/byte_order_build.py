"""Check byte order: the instrumented build and its run (docs/PORTING.md, "Byte-order findings").

The port is built once more, in a folder of its own (port/wasm/build-byte-order), from the same save with every
multi-byte access in the game's C wrapped in a call to the recorder (port/byte_order_rewrite.py: the compiler's syntax
tree says which accesses they are), and the host built with the recorder (consoles/n64/port_glue/byte_order.c) and its
hooks (host.c, PORT_BYTE_ORDER). The program then plays the scripted controller as Scan for rendering faults does, and
the recorder writes build/byte-order/report.tsv under the project, which port/byte_order.py reads. Nothing here runs the
console's own build: the instrumented copy exists only to be played once.

A file whose rewrite doesn't compile keeps its original C (counted in the log): one odd construct costs that file's
findings, not the check.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ..network import NetworkError
from . import byte_order, byte_order_rewrite

CACHE = "bo-cache"  # the rewritten C of each file, kept by the original's digest: a rebuild rewrites only what changed
LIMIT = 600  # seconds of the game's own time a check may run


def _flags(flags: list, include: Path, extra: list) -> list:
    return [*flags, *extra, "-I", str(include)]


def instrument(out: Path, zig, flags: list, env: dict, log, parallel) -> dict:
    """Rewrite every C file the build gathered in out/src in place. `parallel` is the build's own (jobs, work, log,
    what, step) runner. Returns {"files": n, "accesses": n, "kept": [names left as they were]}."""
    from .wasm import build
    include = out / "include"
    cache = out / CACHE
    cache.mkdir(parents=True, exist_ok=True)
    headers = build._digest(*(p.read_bytes() for p in sorted(include.glob("*.h"))))
    flagged = build._digest(*flags, byte_order_rewrite.PRELUDE, Path(byte_order_rewrite.__file__).read_bytes())
    totals = {"files": 0, "accesses": 0, "kept": []}
    lock = threading.Lock()

    def one(name: str):
        path = out / "src" / name
        original = path.read_text(encoding="utf-8")
        key = build._digest(original, headers, flagged)
        record = cache / (name + ".json")
        try:
            saved = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else None
        except ValueError:
            saved = None
        if saved and saved.get("key") == key:
            text, count = saved["text"], saved["count"]
        else:
            text, count = _rewrite(zig, flags, include, path, name, original, env)
            record.write_text(json.dumps({"key": key, "text": text, "count": count}), encoding="utf-8")
        with lock:
            if text is None:
                totals["kept"].append(name)
            else:
                totals["files"] += 1
                totals["accesses"] += count
        if text is not None and text != original:
            path.write_text(text, encoding="utf-8")
        return None

    sources = sorted(p.name for p in (out / "src").glob("*.c"))
    log(f"recording the byte order of the game's accesses ({len(sources)} files)")
    if failed := parallel(sources, one, log, "files"):
        raise NetworkError("the byte-order rewrite failed: " + "; ".join(failed[:3]))
    log(f"{totals['accesses']:,} accesses in {totals['files']} files record their byte order"
        + (f"; {len(totals['kept'])} files keep their original C ({', '.join(sorted(totals['kept'])[:4])}"
           f"{'…' if len(totals['kept']) > 4 else ''}): their rewrite didn't compile" if totals["kept"] else ""))
    return totals


def _rewrite(zig, flags: list, include: Path, path: Path, name: str, original: str, env: dict):
    """(rewritten text, accesses), or (None, 0) for a file that keeps its C: the tree wasn't readable, or the rewrite
    doesn't compile."""
    for extra in ([], ["-DPORT=1"]):  # as the build compiles a file: with PORT only when it needs it
        argv = _flags(flags, include, extra)
        try:
            tree = byte_order_rewrite.ast_of([zig, "cc"], argv, path, env)
        except (ValueError, subprocess.SubprocessError, OSError):
            continue
        text, count = byte_order_rewrite.rewrite(original, tree, name, str(path))
        if not count:
            return original, 0
        probe = path.with_name(f".bo-{path.name}")
        probe_object = probe.with_suffix(".o")
        probe.write_text(text, encoding="utf-8")
        try:
            # compiled, not `-fsyntax-only`: the pinned Zig's driver stops that with "FileNotFound" (it wants an output),
            # so every rewrite looked as if it didn't compile and kept its C
            done = subprocess.run([str(a) for a in (zig, "cc", *argv, "-c", "-o", probe_object, probe)], capture_output=True,
                                  text=True, env=env, encoding="utf-8", errors="replace")
        finally:
            probe.unlink(missing_ok=True)
            probe_object.unlink(missing_ok=True)
        if not done.returncode:
            return text, count
    return None, 0


def run(program: Path, rom: Path, report: Path, *, seconds: int, input: str, env: dict | None = None, log=print) -> str | None:
    """Play the instrumented program headless with a scripted controller for `seconds` of the game's own time (virtual
    time, as Scan for rendering faults), the recorder writing `report`. Returns the game's last line if it stopped
    early (what it showed is still in the report)."""
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    environment = {**os.environ, **(env or {}), "DECOMP_BYTE_ORDER_REPORT": str(report), "PORT_VTIME": "1"}
    for key in ("PORT_LIVE", "PORT_WINDOW", "PORT_RT64", "PORT_FRAMES"):
        environment.pop(key, None)
    if input.strip():
        environment["PORT_INPUT"] = input.strip().replace("\n", ",")
        environment["PORT_INPUT_CLOCK"] = "vi"
    stop = getattr(log, "cancel_event", None) or threading.Event()
    run_log = report.parent / "run.log"
    with run_log.open("w", encoding="utf-8") as sink:
        proc = subprocess.Popen([str(program), str(rom), str(seconds)], cwd=program.parent, env=environment,
                                stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    started = time.monotonic()
    deadline = started + max(300, seconds * 40)  # the instrumented game is slow: every access takes a lock
    try:
        while proc.poll() is None:
            getattr(log, "check_cancel", lambda: None)()
            if stop.is_set():
                raise NetworkError("The check was stopped.")
            if time.monotonic() > deadline:
                raise NetworkError(f"The game didn't finish {seconds} seconds in {deadline - started:.0f} s: see {run_log}")
            getattr(log, "progress", lambda *a, **k: None)(
                {"phase": "Running the game", "step": 2, "steps": 2, "done": min(int(time.monotonic() - started), seconds * 40),
                 "total": seconds * 40})
            time.sleep(0.5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if proc.returncode:
        lines = run_log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        return (lines[-1] if lines else f"stopped with status {proc.returncode}")[:300]
    return None


def check(net, slug: str, *, seconds: int = 60, input: str = "", log=print) -> dict:
    """Build the instrumented port, play it and keep the recorder's report: the summary (port/byte_order.summary)."""
    from .wasm import build, play

    repo, cfg, rom = play.game(net, slug)
    report = getattr(log, "progress", None) or (lambda value: None)
    report({"phase": "Building the instrumented port", "step": 1, "steps": 2})
    program = build.build(repo, console=cfg.get("platform", "n64"), log=log, byte_order=True, **play.inputs(net, slug, log))
    root = Path(net.project_row(slug, sync=False)["root"])
    path = byte_order.report_file(root)
    scratch = path.parent / "run"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    env = {"PORT_SAVE": str(scratch / "game.eep"), "PORT_SRAM": str(scratch / "game.sra"), "PORT_FLASH": str(scratch / "game.fla")}
    if memory := (cfg.get("rom") or {}).get("memory_size"):
        env["PORT_MEMSIZE"] = str(memory)
    log(f"Running the instrumented game for {seconds} seconds of its own time.")
    try:
        ended = run(program, rom, path, seconds=seconds, input=input, env=env, log=log)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if not path.is_file():
        raise NetworkError("The game ended before the recorder wrote its report" + (f" ({ended})" if ended else "")
                           + f": see {path.parent / 'run.log'}")
    saved = byte_order.summary(root) or {}
    settings = {"at": time.time(), "seconds": seconds, "input": input.strip(), "stopped": ended}
    (path.parent / "last.json").write_text(json.dumps(settings), encoding="utf-8")
    if ended:
        log(f"The game stopped early: {ended}")
    log(f"{saved.get('reads', 0):,} reads on {saved.get('lines', 0)} lines saw different bytes than the console's"
        if saved.get("lines") else "No read saw bytes written at another size.")
    return {k: v for k, v in saved.items() if k != "findings"} | {"settings": settings}
