"""Logs for a bug report in one zip: what the user attaches to an issue (or sends us) when decompdecomp crashed or hung.

`bundle(internal)` writes `<internal>/diagnostics/decomp-diagnostics-<time>.zip` holding the end of each log in
`<internal>/logs/` (decomp.log and its rotations, faulthandler.log), the MCP gateway's journal, `server.json` without
its secret, the recent macOS/Windows crash reports for this app's processes, and `system.txt` (version, computer, and
every thread's stack when the app is still answering). Every text file is redacted first: the user's home folder and
name, API keys and tokens never leave the computer in it.

`install(internal, log)` is called at start-up. It sends hard crashes (a segfault in a native library) and, on a
signal, every thread's stack to `logs/faulthandler.log`: a hang can't write its own report, so `decomp diagnostics`
(cli.py) signals the running app, waits a moment and zips whatever the log then holds.
"""

from __future__ import annotations

import faulthandler
import getpass
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
import zipfile
from pathlib import Path

TAIL_BYTES = 4 << 20  # the end of each log; the rotated copies carry the earlier hours
JOURNAL_BYTES = 512 << 10
KEEP_BUNDLES = 5  # older zips are deleted, they are made again on demand
CRASH_REPORT_DAYS = 7
CRASH_REPORT_LIMIT = 3
CRASH_REPORT_BYTES = 256 << 10
_dump_stream = None  # faulthandler needs its file kept open for as long as the app runs

_SECRET = re.compile(
    r"(?i)(\b(?:sk|ghp|gho|ghs|github_pat|xox[abp]|AIza)[-_A-Za-z0-9]{16,})"
    r"|((?:api[_-]?key|token|secret|password|authorization|bearer)[\"']?\s*[:=]?\s*[\"']?)([A-Za-z0-9._~+/=-]{12,})")


def redact(text: str) -> str:
    """The text with this user's folder, name and anything key-shaped replaced."""
    home = str(Path.home())
    for variant in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
        if len(variant) > 3:
            text = text.replace(variant, "~")
    try:
        name = getpass.getuser()
    except (OSError, KeyError, ImportError):
        name = ""
    if len(name) > 2:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", "<user>", text)
    return _SECRET.sub(lambda m: "<redacted>" if m.group(1) else f"{m.group(2)}<redacted>", text)


def tail(path: Path, limit: int = TAIL_BYTES) -> str:
    """The last `limit` bytes of a file as text, from a whole line; never reads the whole of a growing log."""
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - limit))
            data = stream.read().decode("utf-8", "replace")
    except OSError:
        return ""
    if size > limit and "\n" in data:
        data = data.split("\n", 1)[1]
    return data


def thread_stacks() -> str:
    """Every thread of this process and where it is: what a hang is stuck on, when the app can still answer."""
    import threading
    names = {t.ident: t.name for t in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():
        parts.append(f"--- thread {names.get(ident, '?')} ({ident})\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(parts)


def install(internal: Path, log) -> None:
    """Hard crashes and, on SIGUSR1, all thread stacks go to logs/faulthandler.log (never raises)."""
    global _dump_stream
    try:
        folder = internal / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "faulthandler.log"
        if path.exists() and path.stat().st_size > TAIL_BYTES:
            path.replace(folder / "faulthandler.log.1")
        _dump_stream = path.open("a", encoding="utf-8")
        _dump_stream.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} started\n")
        _dump_stream.flush()
        faulthandler.enable(file=_dump_stream, all_threads=True)
        if hasattr(signal, "SIGUSR1"):
            faulthandler.register(signal.SIGUSR1, file=_dump_stream, all_threads=True, chain=False)
    except (OSError, ValueError, RuntimeError) as error:
        log.warning("couldn't set up the crash and hang dump: %s", error)


def _crash_reports() -> list[Path]:
    """The operating system's own reports of this app's recent crashes (macOS .ips, Windows WER), newest first."""
    cutoff = time.time() - CRASH_REPORT_DAYS * 86400
    folders = [Path.home() / "Library" / "Logs" / "DiagnosticReports"]
    found = []
    for folder in folders:
        try:
            for path in folder.iterdir():
                if path.suffix in (".ips", ".crash") and re.search(r"(?i)python|decomp", path.name) \
                        and path.stat().st_mtime >= cutoff:
                    found.append(path)
        except OSError:
            continue
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:CRASH_REPORT_LIMIT]


def _system_text(internal: Path, stacks: bool) -> str:
    from . import build_info, edition
    lines = [f"{edition.NAME} {build_info.label()}", f"made {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
             f"platform {platform.platform()} ({platform.machine()})", f"python {sys.version.split()[0]} {sys.executable}",
             f"cpus {os.cpu_count()}"]
    try:
        free = shutil.disk_usage(internal).free
        lines.append(f"disk free at data folder: {free >> 30} GiB")
    except OSError:
        pass
    try:
        import psutil
        memory = psutil.virtual_memory()
        lines.append(f"memory {memory.available >> 20} MiB free of {memory.total >> 20} MiB")
        me = psutil.Process()
        lines.append(f"this process: {me.memory_info().rss >> 20} MiB, {me.num_threads()} threads, "
                     f"{len(me.children(recursive=True))} child processes")
    except Exception:  # psutil is optional; any failure here must not stop the bundle
        pass
    if stacks:
        lines += ["", "== thread stacks when this report was made ==", thread_stacks()]
    return "\n".join(lines)


def _server_json(internal: Path) -> str:
    try:
        data = json.loads((internal / "server.json").read_text())
    except (OSError, ValueError):
        return ""
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if "secret" not in k.lower() and "token" not in k.lower()}
    return json.dumps(data, indent=1)


def bundle(internal: Path, *, stacks: bool = True) -> Path:
    """Make the zip and return its path. `stacks`: add this process's thread stacks (only when running in the app)."""
    folder = internal / "diagnostics"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"decomp-diagnostics-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    files: dict[str, str] = {"system.txt": _system_text(internal, stacks)}
    logs = internal / "logs"
    try:
        names = sorted(p for p in logs.iterdir() if p.is_file() and ".log" in p.name)
    except OSError:
        names = []
    for source in names:
        files[f"logs/{source.name}"] = tail(source)
    if text := tail(internal / "mcp-gateway-journal.jsonl", JOURNAL_BYTES):
        files["mcp-gateway-journal.jsonl"] = text
    if text := _server_json(internal):
        files["server.json"] = text
    for report in _crash_reports():
        files[f"crash-reports/{report.name}"] = tail(report, CRASH_REPORT_BYTES)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, redact(text))
    for old in sorted(folder.glob("decomp-diagnostics-*.zip"))[:-KEEP_BUNDLES]:
        old.unlink(missing_ok=True)
    return path


def reveal(path: Path) -> bool:
    """Show the file in the system's file manager, selected where it can be. False when nothing could be opened."""
    try:
        if sys.platform == "darwin":
            command = ["open", "-R", str(path)]
        elif sys.platform == "win32":
            command = ["explorer", f"/select,{path}"]
        else:
            command = ["xdg-open", str(path.parent)]
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def dump_running(pid: int, internal: Path, wait: float = 1.5) -> bool:
    """Ask a running (maybe hung) app to write every thread's stack to logs/faulthandler.log. Where signals can't."""
    if not hasattr(signal, "SIGUSR1") or pid <= 0:
        return False
    # an app from before install() would be killed by the signal: only one that wrote its pid here has a handler
    if f"pid {pid} started" not in tail(internal / "logs" / "faulthandler.log", 1 << 16):
        return False
    try:
        os.kill(pid, signal.SIGUSR1)
    except OSError:
        return False
    time.sleep(wait)
    return True
