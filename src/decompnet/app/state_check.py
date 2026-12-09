"""Check state: the first frame, object and field where the port's game state goes another way than the console's.
(Porting tab, next to Check pictures; docs/PORTING.md, "Comparing state")

A picture that differs says a frame is wrong; the structs behind it say where the port went wrong first. This runs the
ROM in the reversing emulator and the port through the same controller script (port/frame_compare.run_both, as Check
pictures does), reads the regions the user named from each side's RAM at the chosen frames (port/state_log.py: the
project's recovered struct layouts and symbols name the fields) and keeps the first difference and the list after it in
the project's build folder."""
from __future__ import annotations

import bisect
import json
import os
import shutil
import threading
import time
from pathlib import Path

from .. import structs
from ..network import NetworkError
from ..port import state_log

FRAMES = 40  # moments read, spread from the 600th graphics task (the game has read its save by then)
FIRST = 600


def folder(root: Path) -> Path:
    return Path(root) / "build" / "state"


def results_file(root: Path) -> Path:
    return folder(root) / "results.json"


def points(tasks: int, count: int = FRAMES) -> list[int]:
    """`count` graphics tasks spread over `tasks`, starting at the 600th (every task of a short run)."""
    tasks = max(int(tasks), 2)
    first = min(FIRST, tasks - 1)
    step = max((tasks - first) // max(count - 1, 1), 1)
    return sorted({min(first + i * step, tasks) for i in range(count)})


class SymbolDescriptions:
    """Plain-English descriptions of a project's data symbols, looked up by name or address (including offsets inside a symbol)."""

    def __init__(self, rows=()):
        self.by_name: dict[str, str] = {}
        self.by_addr: dict[int, str] = {}
        entries = []
        for row in rows:
            keys = row.keys()
            name = str(row["name"] or "") if "name" in keys else ""
            desc = " ".join(str(row["description"] or "").split()) if "description" in keys else ""
            if not desc:
                continue
            if name:
                self.by_name[name] = desc
            addr = row["address"] if "address" in keys else None
            if addr is not None:
                a = int(addr) & 0xFFFFFFFF
                size = int((row["size"] if "size" in keys else 0) or 0)
                self.by_addr[a] = desc
                entries.append((a, size, desc))
        self.entries = sorted(entries)
        self.starts = [e[0] for e in self.entries]

    def get(self, address: int | None = None, name: str | None = None) -> str:
        if name and name in self.by_name:
            return self.by_name[name]
        if address is not None:
            a = int(address) & 0xFFFFFFFF
            if a in self.by_addr:
                return self.by_addr[a]
            i = bisect.bisect_right(self.starts, a) - 1
            if i >= 0:
                start, size, desc = self.entries[i]
                if a - start < (size or 0x100):
                    return desc
        return ""


def symbol_descriptions(net, project_id: int) -> SymbolDescriptions:
    """Non-empty `symbols.description` entries for the project."""
    store = net.project_store(project_id)
    rows = store.all(
        "SELECT name, address, size, description FROM symbols "
        "WHERE project_id=? AND description IS NOT NULL AND TRIM(description) <> ''",
        project_id,
    )
    return SymbolDescriptions(rows)


def resolver(net, proj):
    """(symbol -> address, address -> recovered struct layout or None) for the project: what names a region's fields."""
    syms = net.symbols(proj["id"])
    found = net.structs(proj)

    def layout_for(address: int):
        if found is None:
            return None
        t = found.type_of((structs.GLOBAL, address - syms.name_at(address)[1]))
        return found.layout(t) if t is not None else None
    return syms.resolve, layout_for


def check(net, slug: str, tasks: int, inputs: str, regions_text: str, pointers: bool = False, dev_boot: bool = False, log=print) -> dict:
    """Run the comparison (a background job): the summary, saved in results_file."""
    from ..port import dev_boot as recipe
    from ..port import frame_compare
    from ..port.wasm import build, play
    with net.progress.view():
        proj = net.project_row(slug)
        console = net.console(proj)
        resolve, layout_for = resolver(net, proj)
        descriptions = symbol_descriptions(net, proj["id"])
    if console.emulator is None or not net.is_rom(proj):
        raise NetworkError(f"{console.name} has no reversing emulator in decompdecomp yet: state is checked on N64 games for now")
    if console.emulator.installed() is None:
        raise NetworkError("The reversing emulator isn't installed: install mupenRE under Compilers & tools → Tools.")
    regions = state_log.parse_regions(regions_text, resolve, layout_for, descriptions.get)
    if not regions:
        raise NetworkError("Name at least one region to read: a line `name symbol-or-address size [count]`, e.g. `player gPlayer 0x80 4`")
    stop = getattr(log, "cancel_event", None) or threading.Event()
    report = getattr(log, "progress", None) or (lambda value: None)
    root = Path(proj["root"])
    out = folder(root)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    work = out / "work"
    report({"phase": "Building the port", "step": 1, "steps": 3})
    repo, cfg, rom = play.game(net, slug)
    from .analysis_image import original_path
    console_rom = original_path(proj, cfg)
    program = build.build(repo, console=cfg.get("platform", "n64"), log=log, **play.inputs(net, slug, log))
    chosen = points(tasks)
    started = recipe.for_checks(net, slug, work) if dev_boot else None  # both sides start in the dev boot's state

    def progress(text: str, done: int, total: int) -> None:
        log(text)
        report({"phase": text, "step": 2, "steps": 3, "done": done, "total": total})

    try:
        _, theirs, ours = frame_compare.run_both(program, rom, chosen, inputs.strip(), work, stop=stop.is_set, progress=progress,
                                                 console_rom=console_rom, build_renderer=False, dev_boot=started)
        frames_console = {n: state_log.capture(p.read_bytes(), regions) for n, p in theirs.items() if n in chosen}
        frames_port = {n: state_log.capture(p.read_bytes(), regions) for n, p in ours.items()}
    finally:
        shutil.rmtree(work, ignore_errors=True)  # the RAM dumps: 8 MB each
    if stop.is_set():
        raise NetworkError("Stopped: no state was kept for this run.")
    if len(frames_port) * 2 < len(chosen):
        raise NetworkError(f"The port reached {len(frames_port)} of the {len(chosen)} frames to read, so no result is kept: it stopped "
                           "or stalled before them. Run it again, or try a shorter run.")
    state_log.write(out / "console.json", regions, frames_console)
    state_log.write(out / "port.json", regions, frames_port)
    result = state_log.diff(regions, frames_console, frames_port, pointers=pointers)
    saved = {"at": time.time(), "settings": {"tasks": int(tasks), "input": inputs.strip(), "regions": regions_text,
                                             "pointers": bool(pointers)}, "result": result}
    tmp = results_file(root).with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    os.replace(tmp, results_file(root))
    counts = summary(root) or {}
    log(counts.get("sentence") or "The state matches at every frame read")
    return counts


def summary(root: Path, descriptions: SymbolDescriptions | None = None) -> dict | None:
    """The last Check state, for the Porting tab: None before one ran. `first` names the first difference (`sentence` says it
    in words), `list` the differences in frame order, `by_region` where each region first goes wrong. When `descriptions`
    is given, entries without a saved description are enriched from the project's current `symbols.description`."""
    path = results_file(root)
    try:
        saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except ValueError:
        return None
    if not saved:
        return None
    r = saved["result"]
    first = r.get("first")
    items = r["list"]
    by_region = r["by_region"]
    if descriptions is not None:
        region_addrs: dict[str, int] = {}
        for item in items:
            if item.get("region") and item.get("address") is not None:
                region_addrs.setdefault(item["region"], item["address"])
            if not item.get("description"):
                desc = descriptions.get(item.get("address"), item.get("region"))
                if desc:
                    item["description"] = desc
        if first and not first.get("description"):
            desc = descriptions.get(first.get("address"), first.get("region"))
            if desc:
                first["description"] = desc
        for name, slot in by_region.items():
            if not slot.get("description"):
                desc = descriptions.get(region_addrs.get(name), name)
                if desc:
                    slot["description"] = desc
    return {"at": saved.get("at"), "settings": saved.get("settings"), "frames": r["frames"],
            "differing_frames": r["differing_frames"], "differences": r["differences"], "first": first,
            "sentence": state_log.describe(first) if first else None, "list": items, "by_region": by_region,
            "only": r.get("only", [])}

