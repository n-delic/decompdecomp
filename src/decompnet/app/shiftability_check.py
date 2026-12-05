"""Does the game still run when code or data changes size? (Survives size changes, Porting tab)

Exports a temporary rebuildable tree, relinks the image with padding injected into each chosen section (.text, .data,
.rodata, .bss) via `build.py shift`, updates the console's boot checksum, and runs each shifted image in the reversing
emulator against the original image's frames (port/frame_compare.py). Results and side-by-side PNGs of any differing
frames are saved in the project's build folder (derived from the ROM: git ignores it)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..consoles import EXPORT
from ..network import NetworkError

DEFAULT_DELTA = 0x1000
DEFAULT_TASKS = 2000
DEFAULT_SECTIONS = ("text", "data", "rodata", "bss")
TOLERANCE = 3


def folder(root: Path) -> Path:
    return Path(root) / "build" / "shiftability"


def results_file(root: Path) -> Path:
    return folder(root) / "results.json"


def image_path(root: Path, name: str) -> Path | None:
    """A saved side-by-side PNG of the last shiftability check, guarded against path traversal."""
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".png"):
        return None
    path = folder(root) / name
    return path if path.is_file() else None


def normalize_sections(sections) -> list[str]:
    """Validate and deduplicate requested shift sections while preserving canonical order."""
    if sections is None:
        return list(DEFAULT_SECTIONS)
    if isinstance(sections, str):
        raw = [part.strip().lower() for part in sections.split(",") if part.strip()]
    else:
        raw = [str(part).strip().lower() for part in sections if str(part).strip()]
    if not raw:
        raise NetworkError("Choose at least one section to shift (text, data, rodata, bss)")
    unknown = [s for s in raw if s not in DEFAULT_SECTIONS]
    if unknown:
        raise NetworkError(f"Unknown section(s): {', '.join(unknown)} (choose from {', '.join(DEFAULT_SECTIONS)})")
    wanted = set(raw)
    return [s for s in DEFAULT_SECTIONS if s in wanted]


def normalize_delta(delta) -> int:
    """Validate and 16-byte align a shift size in bytes."""
    try:
        value = int(delta, 0) if isinstance(delta, str) else int(delta)
    except (TypeError, ValueError):
        raise NetworkError("Shift size must be a number of bytes (e.g. 4096 or 0x1000)") from None
    if not 16 <= value <= 0x100000:
        raise NetworkError("Shift size must be between 16 bytes and 1,048,576 bytes (1 MiB)")
    return (value + 15) & ~15


def _worst(picture: dict) -> float:
    return picture["near_pct"] if picture.get("near_pct") is not None else picture["differ_pct"]


def classify_probe(section: str, delta: int, pictures: list[dict], *, build_error: str | None = None,
                   run_error: str | None = None, info: dict | None = None) -> dict:
    """Summarize one shifted-build probe into a status and counts for results.json and the UI."""
    info = info or {}
    base = {
        "section": section,
        "delta": int(delta),
        "rom_growth": int(info.get("rom_growth", 0)),
        "pinned_count": int(info.get("pinned_count", 0)),
        "pinned": list(info.get("pinned", []))[:20],
    }
    if build_error:
        return {**base, "status": "link_failed", "passed": False, "detail": build_error.strip(),
                "compared": 0, "same": 0, "differ": 0, "missing": 0, "differing": []}
    if run_error:
        return {**base, "status": "crashed", "passed": False, "detail": run_error.strip(),
                "compared": 0, "same": 0, "differ": 0, "missing": 0, "differing": []}

    compared = [p for p in pictures if "differ_pct" in p]
    exact = [p for p in compared if p["differ_pct"] == 0]
    near = [p for p in compared if p["differ_pct"] > 0 and _worst(p) == 0]
    differing = sorted((p for p in compared if _worst(p) > 0), key=_worst, reverse=True)
    missing_shifted = [p for p in pictures if p.get("missing") == "shifted"]
    moments = {p["task"] for p in pictures}
    missed_tasks = {p["task"] for p in missing_shifted}

    counts = {
        **base,
        "compared": len(compared),
        "exact": len(exact),
        "shifted": len(near),
        "same": len(exact) + len(near),
        "differ": len(differing),
        "missing": len(missing_shifted),
        "differing": [{"task": p["task"], "image": p["image"], "differ_pct": p["differ_pct"],
                       "near_pct": p.get("near_pct"), "file": p.get("file")} for p in differing[:20]],
    }
    if moments and (len(missed_tasks) * 2 > len(moments) or (not compared and missed_tasks)):
        return {**counts, "status": "stalled", "passed": False,
                "detail": f"Shifted ROM stalled or crashed before reaching {len(missed_tasks)} of {len(moments)} frames."}
    if differing:
        return {**counts, "status": "differs", "passed": False,
                "detail": f"{len(differing)} of {len(compared)} pictures differ from the original ROM."}
    if compared:
        return {**counts, "status": "passed", "passed": True,
                "detail": f"All {len(compared)} pictures match the original ROM."}
    return {**counts, "status": "inconclusive", "passed": False,
            "detail": "No graphics tasks were drawn in the compared windows."}


def _short_error(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return "build failed"
    return " | ".join(lines[-3:])[:400]


def check(net, slug: str, *, delta: int = DEFAULT_DELTA, sections=DEFAULT_SECTIONS, tasks: int = DEFAULT_TASKS,
          inputs: str = "", tolerance: int = TOLERANCE, log=print) -> dict:
    """Run shiftability probes (a background job) and save the summary in results_file."""
    from ..port import frame_compare
    from ..rom.export import export_rom
    from . import picture_check
    from .analysis_image import original_path

    with net.progress.view():
        proj = net.project_row(slug)
        console = net.console(proj)
        cfg = net.config(proj)
    if console.emulator is None or not net.is_rom(proj) or EXPORT not in console.features:
        raise NetworkError(f"{console.name} does not support shiftability checks yet: needs a rebuildable ROM export "
                           "and a reversing emulator.")
    if console.emulator.installed() is None:
        raise NetworkError("The reversing emulator isn't installed: install mupenRE under Compilers & tools → Tools.")

    chosen_sections = normalize_sections(sections)
    aligned_delta = normalize_delta(delta)
    if not 700 <= int(tasks) <= 60000:
        raise NetworkError("Run the game for 700 to 60,000 of its frames (graphics tasks)")
    if not 0 <= int(tolerance) <= 8:
        raise NetworkError("The tolerance is 0 to 8 pixels")

    stop = getattr(log, "cancel_event", None) or threading.Event()
    report = getattr(log, "progress", None) or (lambda value: None)
    root = Path(proj["root"])
    out = folder(root)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    console_rom = original_path(proj, cfg)
    chosen = picture_check.points(int(tasks))
    total_steps = len(chosen_sections) + 2
    work = out / "work"
    export_dir = out / "export"
    probes: list[dict] = []

    try:
        report({"phase": "Exporting rebuildable ROM tree", "step": 1, "steps": total_steps})
        log("Exporting rebuildable tree for shiftability probes...")
        export_rom(net, slug, export_dir, console, log)
        if stop.is_set():
            raise NetworkError("Stopped: no shiftability results were kept for this run.")

        report({"phase": "Running original ROM baseline in emulator", "step": 2, "steps": total_steps})
        log("Building renderer and capturing baseline frames from the original ROM...")
        program = frame_compare.build(work)
        baseline_work = work / "baseline"
        baseline_work.mkdir(parents=True, exist_ok=True)
        baseline_dumps = frame_compare.run_console(console_rom, chosen, inputs.strip(), baseline_work, "frames",
                                                   stop=stop.is_set)
        if stop.is_set():
            raise NetworkError("Stopped: no shiftability results were kept for this run.")
        if not baseline_dumps:
            raise NetworkError("The original ROM produced no graphics tasks in the emulator: cannot compare shifts.")

        for index, section in enumerate(chosen_sections, start=1):
            if stop.is_set():
                raise NetworkError("Stopped: no shiftability results were kept for this run.")
            step_num = index + 2
            report({"phase": f"Testing .{section} +0x{aligned_delta:X}", "step": step_num, "steps": total_steps,
                    "done": index - 1, "total": len(chosen_sections)})
            log(f"Building shifted ROM: .{section} +0x{aligned_delta:X}...")
            shifted_rom = work / f"shifted_{section}.z64"
            info_json = work / f"shifted_{section}.json"
            proc = subprocess.run(
                [sys.executable, str(export_dir / "build.py"), "shift", f"{section}=0x{aligned_delta:X}",
                 str(shifted_rom), str(info_json)],
                cwd=export_dir, capture_output=True, text=True,
            )
            info = json.loads(info_json.read_text(encoding="utf-8")) if info_json.is_file() else {}
            if proc.returncode != 0 or not shifted_rom.is_file():
                err = _short_error(proc.stderr or proc.stdout)
                log(f".{section}: link failed ({err})")
                probes.append(classify_probe(section, aligned_delta, [], build_error=err, info=info))
                continue

            shifted_rom.write_bytes(console.fix_rom_checksum(shifted_rom.read_bytes()))
            probe_work = work / f"probe_{section}"
            probe_work.mkdir(parents=True, exist_ok=True)
            try:
                log(f"Running shifted ROM (.{section} +0x{aligned_delta:X}) in emulator...")
                try:
                    shifted_dumps = frame_compare.run_console(shifted_rom, chosen, inputs.strip(), probe_work, "frames",
                                                              stop=stop.is_set)
                except Exception as exc:
                    log(f".{section}: emulator error ({exc})")
                    probes.append(classify_probe(section, aligned_delta, [], run_error=str(exc), info=info))
                    continue
                if stop.is_set():
                    raise NetworkError("Stopped: no shiftability results were kept for this run.")
                pictures = frame_compare.compare_rom_dumps(
                    program, baseline_dumps, shifted_dumps, chosen, probe_work, out,
                    prefix=f"{section}_", tolerance=int(tolerance), stop=stop.is_set,
                )
                probe = classify_probe(section, aligned_delta, pictures, info=info)
                log(f".{section} +0x{aligned_delta:X}: {probe['status']} — {probe['detail']}")
                probes.append(probe)
            finally:
                shutil.rmtree(probe_work, ignore_errors=True)
                shifted_rom.unlink(missing_ok=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(export_dir, ignore_errors=True)

    saved = {
        "at": time.time(),
        "settings": {
            "delta": aligned_delta,
            "sections": chosen_sections,
            "tasks": int(tasks),
            "input": inputs.strip(),
            "tolerance": int(tolerance),
        },
        "probes": probes,
    }
    tmp = results_file(root).with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    os.replace(tmp, results_file(root))
    counts = summary(root) or {}
    log(f"{counts.get('passed', 0)} of {counts.get('total', 0)} shift probes passed")
    return counts


def summary(root: Path) -> dict | None:
    """The last shiftability check, counted (Port readiness): None before one ran."""
    path = results_file(root)
    try:
        saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except ValueError:
        return None
    if not saved:
        return None
    probes = saved.get("probes", [])
    passed = sum(1 for p in probes if p.get("passed"))
    return {
        "at": saved.get("at"),
        "settings": saved.get("settings"),
        "total": len(probes),
        "passed": passed,
        "failed": len(probes) - passed,
        "probes": probes,
    }
