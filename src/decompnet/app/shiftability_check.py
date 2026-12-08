"""Does the game still run when code or data changes size? (Survives size changes, Porting tab)

Exports a temporary rebuildable tree, relinks the image with padding injected into each chosen section (.text, .data,
.rodata, .bss, or ROM offsets between segments) via `build.py shift`, updates the console's boot checksum, and runs
each shifted image in the reversing emulator against the original image's frames (port/frame_compare.py). When a probe
fails, emulator fault addresses are mapped back to project functions and optional binary-search bisection narrows down
the boundary where shifting stops breaking the game. Results and side-by-side PNGs of any differing frames are saved in
the project's build folder (derived from the ROM: git ignores it)."""
from __future__ import annotations

import json
import os
import re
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
ROM_SECTIONS = ("text", "data", "rodata", "bss", "rom")
PORT_SECTIONS = ("port_data",)
ALL_SECTIONS = (*ROM_SECTIONS, *PORT_SECTIONS)
DEFAULT_SECTIONS = ROM_SECTIONS
BISECTABLE_SECTIONS = frozenset({"text", "data", "rodata", "bss"})
MAX_BISECT_STEPS = 8
TOLERANCE = 3

_ADDR_RE = re.compile(r"(?:0[xX]|(?:PC|pc|EPC|epc|addr|at)\s*[=:]\s*(?:0[xX])?)(80[0-7][0-9A-Fa-f]{5})\b")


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
        raise NetworkError("Choose at least one section to shift (text, data, rodata, bss, rom, port_data)")
    unknown = [s for s in raw if s not in ALL_SECTIONS]
    if unknown:
        raise NetworkError(f"Unknown section(s): {', '.join(unknown)} (choose from {', '.join(ALL_SECTIONS)})")
    wanted = set(raw)
    return [s for s in ALL_SECTIONS if s in wanted]


def normalize_delta(delta) -> int:
    """Validate and 16-byte align a shift size in bytes."""
    try:
        value = int(delta, 0) if isinstance(delta, str) else int(delta)
    except (TypeError, ValueError):
        raise NetworkError("Shift size must be a number of bytes (e.g. 4096 or 0x1000)") from None
    if not 16 <= value <= 0x100000:
        raise NetworkError("Shift size must be between 16 bytes and 1,048,576 bytes (1 MiB)")
    return (value + 15) & ~15


def extract_fault_addresses(errors: list[str]) -> list[int]:
    """Pull unique 32-bit KSEG0 RAM addresses from emulator stderr/error lines, preserving order."""
    seen: set[int] = set()
    out: list[int] = []
    for line in errors or ():
        for match in _ADDR_RE.finditer(line):
            addr = int(match.group(1), 16)
            if addr not in seen:
                seen.add(addr)
                out.append(addr)
    return out


def resolve_symbol(addr: int, functions: list[tuple[int, int, str]], *, delta: int = 0) -> dict | None:
    """Map a runtime address back to a project function (checking `addr - delta` first when text shifted)."""
    candidates = [addr - delta, addr] if delta > 0 else [addr]
    for probe in candidates:
        for vram, size, name in functions:
            if vram <= probe < vram + max(size, 4):
                return {"name": name, "vram": f"0x{vram:08X}", "offset": f"+0x{probe - vram:X}",
                        "raw": f"0x{addr:08X}"}
    return None


def annotate_pinned(pinned: list[dict], function_names: set[str]) -> list[dict]:
    """Tag pinned linker symbols with whether they are project functions (clickable in the drawer)."""
    return [{**item, "is_function": item.get("name") in function_names} for item in (pinned or ())]


def bisect_boundary(candidates: list[int], test_after, *, max_steps: int = MAX_BISECT_STEPS) -> dict | None:
    """Binary-search sorted item VRAMs to find the latest address where shifting at/after it still fails.

    Assumes shifting at `candidates[0]` already failed. `test_after(vram)` returns True when shifting at/after `vram`
    passes, False when it still fails. Returns the culprit boundary (`vram`), the earliest safe boundary
    (`first_safe_vram`, if any passed), step count, and whether the search converged to a single item.
    """
    ordered = sorted(set(candidates))
    if len(ordered) < 2:
        return None
    lo, hi = 0, len(ordered) - 1
    first_safe: int | None = None
    steps = 0
    while lo < hi and steps < max_steps:
        mid = (lo + hi + 1) // 2
        steps += 1
        passed = bool(test_after(ordered[mid]))
        if passed:
            first_safe = ordered[mid]
            hi = mid - 1
        else:
            lo = mid
    return {
        "vram": ordered[lo],
        "vram_hex": f"0x{ordered[lo]:08X}",
        "first_safe_vram": first_safe,
        "first_safe_hex": f"0x{first_safe:08X}" if first_safe is not None else None,
        "steps": steps,
        "exact": lo == hi,
    }


def _worst(picture: dict) -> float:
    return picture["near_pct"] if picture.get("near_pct") is not None else picture["differ_pct"]


def classify_probe(section: str, delta: int, pictures: list[dict], *, build_error: str | None = None,
                   run_error: str | None = None, info: dict | None = None,
                   emulator_info: dict | None = None, functions: list[tuple[int, int, str]] | None = None) -> dict:
    """Summarize one shifted-build probe into a status, counts, and diagnostics for results.json and the UI."""
    info = info or {}
    functions = functions or []
    fn_names = {name for _, _, name in functions}
    base = {
        "section": section,
        "delta": int(delta),
        "rom_growth": int(info.get("rom_growth", 0)),
        "rom_segments_shifted": int(info.get("rom_segments_shifted", 0)),
        "pinned_count": int(info.get("pinned_count", 0)),
        "pinned": annotate_pinned(list(info.get("pinned", []))[:20], fn_names),
    }
    if emulator_info:
        faults = []
        text_delta = delta if section == "text" else 0
        for addr in extract_fault_addresses(emulator_info.get("errors", [])):
            resolved = resolve_symbol(addr, functions, delta=text_delta)
            faults.append(resolved or {"raw": f"0x{addr:08X}"})
        base["emulator"] = {
            "vis": int(emulator_info.get("vis", 0)),
            "timed_out": bool(emulator_info.get("timed_out", False)),
            "errors": list(emulator_info.get("errors", []))[:8],
            "faults": faults[:8],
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
    missing_shifted = [p for p in pictures if p.get("missing") in ("shifted", "port")]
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
    subject = "Shifted port build" if section == "port_data" else "Shifted ROM"
    if moments and (len(missed_tasks) * 2 > len(moments) or (not compared and missed_tasks)):
        extra = ""
        if base.get("emulator"):
            emu = base["emulator"]
            if emu["faults"] and emu["faults"][0].get("name"):
                f0 = emu["faults"][0]
                extra = f" Fault near {f0['name']} ({f0['vram']}{f0['offset']})."
            elif emu["vis"] == 0:
                extra = " Boot halted before first VI."
            else:
                extra = f" Stopped after {emu['vis']} VIs."
        return {**counts, "status": "stalled", "passed": False,
                "detail": f"{subject} stalled or crashed before reaching {len(missed_tasks)} of {len(moments)} frames.{extra}"}
    if differing:
        return {**counts, "status": "differs", "passed": False,
                "detail": f"{len(differing)} of {len(compared)} pictures differ from the original ROM."}
    if compared:
        note = ""
        if section == "rom" and base["rom_segments_shifted"] == 0:
            note = " (no downstream ROM segments after the first code segment)"
        elif section == "port_data":
            note = " (shifted Wasm/PC linear-memory --global-base)"
        return {**counts, "status": "passed", "passed": True,
                "detail": f"All {len(compared)} pictures match the original ROM.{note}"}
    return {**counts, "status": "inconclusive", "passed": False,
            "detail": "No graphics tasks were drawn in the compared windows."}


def _short_error(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return "build failed"
    return " | ".join(lines[-3:])[:400]


def _load_functions(net, proj: dict) -> list[tuple[int, int, str]]:
    """Read (vram, size, name) for all project functions to resolve fault PCs and bisected boundaries."""
    try:
        with net.progress.view():
            rows = net.project_store(proj["id"]).all(
                "SELECT vram, size, name FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram",
                proj["id"],
            )
    except Exception:
        return []
    return [(int(r["vram"]) & 0xFFFFFFFF, int(r["size"] or 0), str(r["name"])) for r in rows]


def check(net, slug: str, *, delta: int = DEFAULT_DELTA, sections=DEFAULT_SECTIONS, tasks: int = DEFAULT_TASKS,
          inputs: str = "", tolerance: int = TOLERANCE, bisect: bool = False, log=print) -> dict:
    """Run shiftability probes (a background job) and save the summary in results_file."""
    from ..port import frame_compare
    from ..rom.export import export_rom
    from . import picture_check
    from .analysis_image import original_path

    with net.progress.view():
        proj = net.project_row(slug)
        console = net.console(proj)
        cfg = json.loads(proj["config"])
    if console.emulator is None or not net.is_rom(proj) or EXPORT not in console.features:
        raise NetworkError(f"{console.name} does not support shiftability checks yet: needs a rebuildable ROM export "
                           "and a reversing emulator.")
    if console.emulator.installed() is None:
        raise NetworkError("The reversing emulator isn't installed: install mupenRE under Compilers & tools → Tools.")

    chosen_sections = normalize_sections(sections)
    rom_sections = [s for s in chosen_sections if s in ROM_SECTIONS]
    want_port_data = "port_data" in chosen_sections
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

    functions = _load_functions(net, proj)
    console_rom = original_path(proj, cfg)
    chosen = picture_check.points(int(tasks))
    total_steps = (len(rom_sections) + 2 if rom_sections else 0) + (1 if want_port_data else 0)
    work = out / "work"
    export_dir = out / "export"
    probes: list[dict] = []
    program: Path | None = None
    baseline_dumps: dict[int, Path] = {}

    def _run_one(section: str, *, shift_after: int | None = None, prefix: str = "",
                 save_diffs: bool = True) -> tuple[dict, dict]:
        tag = f"{section}_{shift_after:08X}" if shift_after is not None else section
        shifted_rom = work / f"shifted_{tag}.z64"
        info_json = work / f"shifted_{tag}.json"
        cmd = [sys.executable, str(export_dir / "build.py"), "shift", f"{section}=0x{aligned_delta:X}",
               str(shifted_rom), str(info_json)]
        if shift_after is not None:
            cmd += ["--after", f"0x{shift_after:08X}"]
        proc = subprocess.run(cmd, cwd=export_dir, capture_output=True, text=True)
        info = json.loads(info_json.read_text(encoding="utf-8")) if info_json.is_file() else {}
        if proc.returncode != 0 or not shifted_rom.is_file():
            err = _short_error(proc.stderr or proc.stdout)
            return classify_probe(section, aligned_delta, [], build_error=err, info=info, functions=functions), info

        shifted_rom.write_bytes(console.fix_rom_checksum(shifted_rom.read_bytes()))
        probe_work = work / f"probe_{tag}"
        probe_work.mkdir(parents=True, exist_ok=True)
        emu_info: dict = {}
        try:
            try:
                shifted_dumps = frame_compare.run_console(
                    shifted_rom, chosen, inputs.strip(), probe_work, "frames",
                    stop=stop.is_set, run_info=emu_info,
                )
            except Exception as exc:
                return classify_probe(section, aligned_delta, [], run_error=str(exc), info=info,
                                      emulator_info=emu_info, functions=functions), info
            if stop.is_set():
                raise NetworkError("Stopped: no shiftability results were kept for this run.")
            diff_out = out if save_diffs else probe_work / "diffs"
            pictures = frame_compare.compare_rom_dumps(
                program, baseline_dumps, shifted_dumps, chosen, probe_work, diff_out,
                prefix=prefix, tolerance=int(tolerance), stop=stop.is_set,
            )
            probe = classify_probe(section, aligned_delta, pictures, info=info,
                                   emulator_info=emu_info, functions=functions)
            return probe, info
        finally:
            shutil.rmtree(probe_work, ignore_errors=True)
            shifted_rom.unlink(missing_ok=True)

    try:
        if rom_sections:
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

            for index, section in enumerate(rom_sections, start=1):
                if stop.is_set():
                    raise NetworkError("Stopped: no shiftability results were kept for this run.")
                step_num = index + 2
                report({"phase": f"Testing .{section} +0x{aligned_delta:X}", "step": step_num, "steps": total_steps,
                        "done": index - 1, "total": len(chosen_sections)})
                log(f"Building and running shifted ROM: .{section} +0x{aligned_delta:X}...")
                probe, info = _run_one(section, prefix=f"{section}_", save_diffs=True)
                log(f".{section} +0x{aligned_delta:X}: {probe['status']} — {probe['detail']}")

                if (bisect and not probe["passed"] and probe["status"] in ("stalled", "differs", "crashed")
                        and section in BISECTABLE_SECTIONS and len(info.get("candidates") or ()) >= 2
                        and not stop.is_set()):
                    log(f"Bisecting .{section} across {len(info['candidates'])} boundaries...")
                    report({"phase": f"Bisecting .{section} failure boundary", "step": step_num, "steps": total_steps})

                    def _probe_after(vram: int, sec: str = section) -> bool:
                        if stop.is_set():
                            raise NetworkError("Stopped: no shiftability results were kept for this run.")
                        sub, _ = _run_one(sec, shift_after=vram, save_diffs=False)
                        log(f"  bisect .{sec} after 0x{vram:08X}: {sub['status']}")
                        return bool(sub["passed"])

                    found = bisect_boundary(info["candidates"], _probe_after)
                    if found:
                        sym = resolve_symbol(found["vram"], functions)
                        if sym:
                            found["symbol"] = sym["name"]
                        probe["bisect"] = found
                        who = f"{found['symbol']} ({found['vram_hex']})" if found.get("symbol") else found["vram_hex"]
                        log(f"  bisect .{section}: failure boundary at {who} ({found['steps']} steps)")

                probes.append(probe)

        if want_port_data:
            if stop.is_set():
                raise NetworkError("Stopped: no shiftability results were kept for this run.")
            step_num = total_steps
            report({"phase": f"Testing port data layout +0x{aligned_delta:X}", "step": step_num, "steps": total_steps,
                    "done": len(probes), "total": len(chosen_sections)})
            if console.port_kit is None or console.port_kit.wasm is None:
                probes.append(classify_probe(
                    "port_data", aligned_delta, [],
                    build_error=f"{console.name} has no WebAssembly/PC port build yet.",
                    functions=functions,
                ))
            else:
                from ..port.wasm import build as wasm_build
                from ..port.wasm import play as wasm_play

                log(f"Building shifted PC/Wasm port (--global-base +0x{aligned_delta:X})...")
                probe_work = work / "probe_port_data"
                port_out = probe_work / "out"
                probe_work.mkdir(parents=True, exist_ok=True)
                try:
                    repo, _, rom = wasm_play.game(net, slug)
                    shifted_program = wasm_build.build(
                        repo, console=cfg.get("platform", "n64"), data_shift=aligned_delta, log=log,
                        **wasm_play.inputs(net, slug, log),
                    )
                    seeds_at = None
                    if (seed_name := picture_check.seeding_function(repo)) is not None:
                        with net.progress.view():
                            row = net.project_store(proj["id"]).one(
                                "SELECT vram FROM functions WHERE project_id=? AND name=?", proj["id"], seed_name
                            )
                        if row is not None and row["vram"]:
                            seeds_at = int(row["vram"]) & 0xFFFFFFFF
                    if stop.is_set():
                        raise NetworkError("Stopped: no shiftability results were kept for this run.")
                    pictures = frame_compare.compare_run(
                        shifted_program, rom, chosen, inputs.strip(), probe_work, port_out,
                        tolerance=int(tolerance), pace=True, seeds_at=seeds_at, stop=stop.is_set,
                        console_rom=console_rom,
                    )
                    if stop.is_set():
                        raise NetworkError("Stopped: no shiftability results were kept for this run.")
                    for pic in pictures:
                        fname = pic.get("file")
                        if fname and (port_out / fname).is_file() and pic.get("differ_pct", 0) > 0:
                            dest_name = f"port_data_{fname}"
                            shutil.copyfile(port_out / fname, out / dest_name)
                            pic["file"] = dest_name
                    probe = classify_probe("port_data", aligned_delta, pictures, functions=functions)
                    log(f".port_data +0x{aligned_delta:X}: {probe['status']} — {probe['detail']}")
                    probes.append(probe)
                except NetworkError as exc:
                    if stop.is_set():
                        raise
                    log(f".port_data: build/run failed ({exc})")
                    probes.append(classify_probe("port_data", aligned_delta, [], build_error=str(exc),
                                                 functions=functions))
                finally:
                    shutil.rmtree(probe_work, ignore_errors=True)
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
            "bisect": bool(bisect),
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
