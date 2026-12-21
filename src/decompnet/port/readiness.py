"""The port readiness report: what still stands between a matched project and a native build of it.

It reads the project's functions, its symbols, its split and its image, and changes nothing: no compiler runs, so it
is quick enough to ask again after every match. The console's port kit (consoles/: `Console.port_kit`) says which
library functions a port gets from the kit and which graphics microcode it renders; a console with no kit still
gets the counts that don't depend on one.

Library code is only what the app has proven is library code (app/sdk_identity.py: full-size signatures, verified
assembly), never what a function's name looks like. A function only named like one is listed as unproven, and
counts as the game's own until it is proven.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..network import IN_BUILD, Network, NetworkError
from ..rom.symbols import address_name

_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
_IDENT = re.compile(r"\b[A-Za-z_]\w*\b")
_HEX = re.compile(r"\b0[xX]([0-9A-Fa-f]{1,8})[uUlL]*\b")
_LIMIT = 40  # names listed per line of the report; the counts are always whole


def _code(source: str) -> str:
    """A function's C without its comments and string literals, which name nothing the port has to move."""
    return _STRING.sub('""', _COMMENT.sub(" ", source or ""))


_UNSHAPED = ("unknown", "repeated bytes", "")  # ROM Explorer's kinds that say nothing of what the bytes are


def _rom_data(net, slug: str, cfg: dict, size: int) -> dict:
    """The image's bytes outside its code segments, which a port takes as assets, and what ROM Explorer's saved
    scan (when there is one) recognised in them. The scan is read, never started: it's ROM Explorer's job."""
    code = sum(max(0, int(s["rom_end"]) - int(s["rom_start"])) for s in cfg.get("segments", [])
               if s.get("rom_end") is not None and s.get("rom_start") is not None)
    out = {"bytes": max(0, size - code), "scanned": False, "stale": False, "kinds": {}, "unshaped": 0}
    from ..app import rom_explorer
    try:
        listing = rom_explorer.listing(net, slug)
    except (NetworkError, KeyError, TypeError, ValueError):
        return out
    if not listing.get("available"):
        return out
    kinds = {}
    for region in listing["regions"]:
        if region.get("kind") != "code":
            kinds[region.get("kind") or "unknown"] = kinds.get(region.get("kind") or "unknown", 0) + int(region["size"])
    out.update(scanned=True, stale=bool(listing.get("stale")), kinds=dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
               unshaped=sum(v for k, v in kinds.items() if k in _UNSHAPED))
    return out


def _pc(net, proj) -> dict | None:
    """The last PC compile (port/pc_compile.py), which this report reads but never runs: it takes minutes."""
    from .pc_compile import summary
    return summary(net, proj)


def _link(net, proj) -> dict | None:
    """What stops the C linking into one PC program, from the last Compile for PC (port/pc_link.py)."""
    from .pc_link import report
    return report(net, proj)


def _calls(net, slug: str) -> dict | None:
    """Matched but suspicious: calls whose C disagrees with the function they call, from the last WebAssembly build
    (port/wasm/calls.py), which this report reads but never runs. None before the game has been built."""
    from ..app import saves
    from .wasm import calls
    from .wasm.play import save_repository
    try:
        repo = save_repository(saves.default_folder(net, slug))
    except NetworkError:
        return None
    proj = net._project(slug)
    matched = {r["name"] for r in net.project_store(proj["id"]).all(
        "SELECT name FROM functions WHERE project_id=? AND status='matched' AND gone_mark IS NULL", proj["id"])}
    return calls.load(repo / "port" / "wasm" / "build", matched=matched)


def _recomp(net, proj) -> dict | None:
    """The last Recompile (app/recompile.py, the console's static recompiler), counted: never run here."""
    from ..app.recompile import summary
    from ..app.recompile_review import findings
    s = summary(net, proj)
    if s is None:
        return None
    return {"functions": s["functions"], "found": len(s["found"]), "stubs": len(s["refused"]),
            "succeeded": s.get("succeeded"), "total": s["functions"] + len(s["found"]),
            "runtime": len(s["runtime"]), "errors": s["error_count"], "files": s["files"], "at": s["at"],
            "folder": s["folder"], "available": net.console(proj).recompiler is not None,
            "discoveries": findings(net, proj, s),
            "error_examples": s.get("errors", [])[:5],
            "stub_examples": [f"{r['name']} ({r['why']})" for r in s["refused"][:8]],
            "found_examples": [f"{f['name']} ({f['why']})" for f in s["found"][:8]]}


def _behaviour(net, proj) -> dict | None:
    """The last Check behaviour (app/behaviour.py): matched functions run both ways, counted. Never run here."""
    from ..app.behaviour import summary
    s = summary(Path(proj["root"]))
    if s is not None:
        s = {k: v for k, v in s.items() if k != "functions_differing"}
    return s


def _render_scan(proj) -> dict | None:
    """The last Scan for rendering faults (port/render_scan.py), counted: the findings come from /api/render-scan."""
    from .render_scan import summary
    saved = summary(Path(proj["root"]))
    if saved is None:
        return None
    return {"at": saved["at"], "settings": saved["settings"], "frames": saved["frames"],
            "flagged": sum(f.get("count", 1) for f in saved["findings"]), "runs": len(saved["findings"]),
            "stopped": saved.get("stopped")}


def _byte_order(proj) -> dict | None:
    """The last byte-order run's findings (port/byte_order.py), read from its report. Never run here."""
    from .byte_order import summary
    return summary(Path(proj["root"]))


def _pictures(net, proj) -> dict | None:
    """The last Check pictures (app/picture_check.py): the port's pictures against the console's, counted. Never run here."""
    from ..app.picture_check import summary
    return summary(Path(proj["root"]))


def _state(net, proj) -> dict | None:
    """The last Check state (app/state_check.py): the first difference in the game's structs against the console's. Never run here."""
    from ..app.state_check import results_file, summary, symbol_descriptions
    root = Path(proj["root"])
    if not results_file(root).is_file():
        return None
    return summary(root, descriptions=symbol_descriptions(net, proj["id"]))


def _sound(net, proj) -> dict | None:
    """The last Check sound (app/sound_check.py): the first difference between the port's sound and the console's. Never run here."""
    from ..app.sound_check import summary
    return summary(Path(proj["root"]))


def _shiftability(net, proj) -> dict | None:
    """The last Check shiftability (app/shiftability_check.py): shifted ROM probes, counted. Never run here."""
    from ..app.shiftability_check import summary
    return summary(Path(proj["root"]))


def _screenshot_sheet(proj) -> dict | None:
    """The last captured screenshot sheet (port/screenshot_sheet.py). Never run here."""
    from .screenshot_sheet import summary
    return summary(Path(proj["root"]))


def _playthrough(net, slug: str) -> dict | None:
    """Saved RAM-verified controller scripts and milestones (port/playthrough.py). Never run here."""
    from . import dev_boot, playthrough
    try:
        items = playthrough.list_playthroughs(net, slug)
        active = items[0] if items else playthrough.read(net, slug)
        recipe = dev_boot.read(net, slug).get("recipe")
        return {
            **active,
            "playthroughs": items,
            "has_dev_boot": bool(recipe),
            "dev_boot_state": str(recipe.get("state") or "") if recipe else "",
        }
    except Exception:  # noqa: BLE001 - optional porting card data
        return None


def _assets(net, slug: str, cached: bool = False) -> dict | None:
    """The asset map as it would be written now (port/asset_map.py), and whether the project's folder has it."""
    from .asset_map import checklist_current, current
    return checklist_current(net, slug) if cached else current(net, slug)


def readiness(net, slug: str) -> dict:
    """Read any project's port blockers without starting project maintenance or building it."""
    with net.progress.view():
        return _readiness(net, slug)


def checklist(net, slug: str) -> dict:
    """Only what STEPS and the runtimes need (mode, code, pc, link, assets, runtimes): a save's README shows that
    checklist, and a save may write it while holding the project's lock. The full report also reads the whole image,
    scans every matched body for data and reads each check's last results; building it there held a game's lock for
    over a minute while its agents waited."""
    with net.progress.view():
        return _readiness(net, slug, full=False)


def _readiness(net, slug: str, full: bool = True) -> dict:
    from ..app.sdk_identity import display_name, identify

    proj = net.project_row(slug)
    rom_mode = net.is_rom(proj)
    console = net.console(proj)
    kit = console.port_kit
    cfg = net.cfg(proj)
    root = Path(proj["root"])
    rows = net.project_store(proj["id"]).all(
        f"SELECT id, name, unit, vram, size, status, matched_source, meta FROM functions WHERE project_id=? AND {IN_BUILD} "
        "ORDER BY vram, id", proj["id"])
    project_source = None
    if not rom_mode:
        from .project import sources
        project_source = sources(proj, rows)
    from .identities import confirmed
    # Imported SDK discovery fingerprints target objects and writes its cache. A report reads recorded proof;
    # it must not launch discovery, rebuild missing references or create operational state in the source tree.
    sdk = (identify(net, proj, net.sdk_functions(proj), include_asm=True, builtin=True) if rom_mode
           else Network.sdk_functions(net, proj)) | confirmed(net, proj)

    code = {"total": len(rows), "c": 0, "replaced": [], "native": [], "glue": [], "library_other": [], "game_asm": [],
            "open": [], "unproven": [], "unread": []}
    game_c = []
    for row in rows:
        r = dict(row)
        if project_source is not None:
            r["matched_source"] = project_source["bodies"].get(r["id"])
        has_c = r["status"] == "matched" and bool(r["matched_source"])
        hint = sdk.get(r["id"])
        if hint:
            name = display_name(hint, r["name"])
            groups = {kit.sdk_group(n) for n in hint.get("names") or [name]} if kit else {None}
            group = ("replaced" if "replaced" in groups else "glue" if "glue" in groups else "native" if "native" in groups
                     else "library_other")
            code[group].append(name)
            if has_c:
                code["c"] += 1
            elif project_source is not None and group in ("native", "library_other"):
                if r["status"] == "asm" or (project_source is not None and r["id"] in project_source["assembly"]):
                    code["game_asm"].append(name)
                elif r["status"] == "matched":
                    code["unread"].append(name)
                else:
                    code["open"].append(name)
            continue
        if kit and kit.sdk_group(r["name"]):
            code["unproven"].append(r["name"])
        if has_c:
            code["c"] += 1
            game_c.append(r)
        elif r["status"] == "asm" or (project_source is not None and r["id"] in project_source["assembly"]):
            code["game_asm"].append(r["name"])
        elif r["status"] == "matched":
            code["unread"].append(r["name"])
        else:
            code["open"].append(r["name"])

    if not full:
        report = {"mode": "rom" if rom_mode else "project",
                  "code": {k: (v if isinstance(v, int) else len(v)) for k, v in code.items()},
                  "pc": _pc(net, proj) if rom_mode else None,
                  "link": _link(net, proj) if rom_mode else None,
                  "assets": _assets(net, slug, cached=True) if rom_mode else None}
        report["runtimes"] = runtimes(kit, report)
        return report

    # Data the C reaches by a symbol defined only by its address: a port needs each as C or as an extracted asset.
    symbols = net.symbols(proj["id"])
    functions = {r["name"] for r in rows}
    data, automatic = set(), set()
    low, high = console.ram
    literals = {}
    for r in game_c:
        text = _code(r["matched_source"])
        for name in set(_IDENT.findall(text)):
            symbol = symbols.by_name.get(name)
            if name in functions or (symbol is None and symbols.resolve(name) is None):
                continue
            if symbol is not None and symbol.kind == "func":
                continue
            if symbol is None and not name.startswith(("D_", "B_")):
                continue  # an automatic name for code (func_, jtbl_) or a local the split doesn't know
            data.add(name)
            if address_name(name):
                automatic.add(name)
        found = [v for v in (int(m.group(1), 16) for m in _HEX.finditer(text)) if high > low and low <= v < high]
        if found:
            literals[r["name"]] = len(found)
    # Data already in C (app/data_units.py): a symbol inside a matched unit's span is reached by name there
    from ..app.data_units import matched
    units = sorted((a, a + (u["span"] or u["size"] or 0)) for a, u in matched(net, proj).items()) if rom_mode else []
    in_c = {n for n in data if (a := symbols.resolve(n)) is not None and any(lo <= a < hi for lo, hi in units)}
    data -= in_c
    automatic -= in_c

    graphics = []
    audio = {"library": "", "need": ""}
    image_path = root / cfg.get("rom", {}).get("file", "")
    image = image_path.read_bytes() if image_path.is_file() else b""
    if kit:
        graphics = kit.microcode(image) if kit.microcode and image else []
        names = [r["name"] for r in rows] + [n for hint in sdk.values() for n in hint.get("names", [])]
        audio = kit.audio(names) if kit.audio else audio

    limitations = {} if rom_mode else {
        "data": "Data lives in the project's own source files; address-only data coverage has not been checked.",
        "addresses": ("Counts cover the function bodies found in the project's source files." if high > low else
                      "Address checks need a recognized console RAM map; zero is not a completed check."),
        "library": "Library counts use recorded SDK identities; this report does not start library detection.",
        "compiles": "Compiling this project's C/C++ for a PC needs its own headers, flags and translation units; "
                    "the project-build port adapter is planned (ROADMAP.md, Ports).",
        "links": "Link checks need objects from the project-build port adapter.",
        "assets": "The project's own asset files and extraction rules need a port asset adapter.",
        "play": "Play and Export need a port-build adapter for this project's source tree; "
                "a matching console build alone is not a runnable port (ROADMAP.md, Ports).",
    }
    report = {
        "mode": "rom" if rom_mode else "project",
        "limitations": limitations,
        "source": ({"files": len(project_source["files"]), "inferred": len(project_source["inferred"]),
                    "problem": project_source["problem"]} if project_source is not None else None),
        "console": console.name or "Unknown platform",
        "kit": {"name": kit.name, "summary": kit.summary} if kit else None,
        "code": {k: (v if isinstance(v, int) else len(v)) for k, v in code.items()},
        "names": {k: v[:_LIMIT] for k, v in code.items() if isinstance(v, list)},
        "graphics": graphics,
        "audio": audio,
        "data": {"symbols": len(data), "automatic": len(automatic), "in_c": len(in_c), "units": len(units),
                 "examples": sorted(automatic or data)[:_LIMIT], "checked": rom_mode},
        "addresses": {"functions": len(literals), "literals": sum(literals.values()),
                      "examples": sorted(literals, key=lambda n: -literals[n])[:_LIMIT],
                      **({"checked": high > low} if not rom_mode else {})},
        "rom_data": _rom_data(net, slug, cfg, len(image)) if rom_mode else {
            "bytes": 0, "scanned": False, "stale": False, "kinds": {}, "unshaped": 0, "available": False},
        "pc": _pc(net, proj) if rom_mode else None,
        "link": _link(net, proj) if rom_mode else None,
        "assets": _assets(net, slug) if rom_mode else None,
        "calls": _calls(net, slug) if rom_mode else None,
        "recomp": _recomp(net, proj) if rom_mode else None,
        "recomp_available": rom_mode and console.recompiler is not None,
        "behaviour": _behaviour(net, proj) if rom_mode else None,
        "render_scan": _render_scan(proj) if rom_mode else None,
        "byte_order": _byte_order(proj) if rom_mode else None,
        "behaviour_available": rom_mode and console.recompiler is not None and console.emulator is not None,
        "pictures": _pictures(net, proj) if rom_mode else None,
        "pictures_available": rom_mode and console.emulator is not None,
        "state": _state(net, proj) if rom_mode else None,
        "sound": _sound(net, proj) if rom_mode else None,
        "shiftability": _shiftability(net, proj) if rom_mode else None,
        "shiftability_available": rom_mode and console.emulator is not None and "export" in console.features,
        "screenshot_sheet": _screenshot_sheet(proj) if rom_mode else None,
        "screenshot_sheet_available": rom_mode and kit is not None and kit.wasm is not None,
        "playthrough": _playthrough(net, slug) if rom_mode else None,
        "playthrough_available": rom_mode and (kit is not None or console.emulator is not None),
    }
    report["blockers"] = blockers(report)
    report["ready"] = not report["blockers"]
    report["runtimes"] = runtimes(kit, report)
    report["build_modes"] = build_modes(kit, report)
    return report


# The checklist steps a native runtime waits for, as the Porting tab names them (js/port.js)
STEPS = {"code": "The game's code in C", "compiles": "Compiles for a PC", "links": "Links for a PC",
         "assets": "Assets extracted"}


def steps_done(report: dict) -> set[str]:
    """Which of STEPS the report shows done. Compiling counts only with no pointers cast to 32-bit integers: a
    native port runs 64-bit (macOS has nothing else)."""
    code, pc, link, assets = report["code"], report.get("pc"), report.get("link"), report.get("assets")
    extracted = (assets or {}).get("extracted")
    done = {"code": bool(code.get("total", 1)) and not code["open"] and not code["game_asm"] and not code.get("unread"),
            "compiles": bool(pc) and not pc["failed"] and not pc["warned"],
            "links": bool(link) and not link["undefined"] and not link["duplicates"],
            "assets": bool(extracted) and extracted["current"] and extracted["mapped"] == extracted["total"]}
    return {step for step, ok in done.items() if ok}


def runtimes(kit, report: dict, mode: str | None = None) -> list[dict]:
    """Report readiness separately for each build mode. The flat report keeps the direct-port prerequisites."""
    done = steps_done(report)
    out = []
    for runtime in kit.runtimes if kit else ():
        if mode and mode not in runtime.modes:
            continue
        missing = [] if mode == "compatibility" else [STEPS[step] for step in runtime.needs if step not in done]
        if report.get("mode") == "project":
            missing.append("A port-build adapter for the project's source tree")
        built = mode in runtime.built_for if mode else bool(runtime.built_for)
        native_play = mode == "compatibility" and runtime.native_adapter is not None
        if native_play and not runtime.native_adapter():
            missing.append("A local macOS RT64 adapter (see docs/PORTING.md)")
        name = "decompdecomp runtime" if mode == "compatibility" and runtime.id == "wasm" else runtime.name
        summary = runtime.compatibility_summary if mode == "compatibility" and runtime.compatibility_summary else runtime.summary
        out.append({"id": runtime.id, "name": name, "summary": summary, "built": built or native_play,
                    "missing": missing, "playable": (built or native_play) and not missing,
                    "exportable": built and not missing})
    return out


def build_modes(kit, report: dict) -> list[dict]:
    modes = (
        ("compatibility", "N64 compatibility (32-bit game memory)",
         "Keeps N64 pointers and data layouts. Uses WebAssembly in browsers and wasm2c for desktop builds. "
         "N64Recomp or the interpreter can cover functions without decompiled C."),
        ("direct", "Direct 64-bit C port",
         "Compiles the game’s C directly for the host. The code needs to compile and link with 64-bit pointers."),
    )
    return [{"id": key, "name": name, "summary": summary, "runtimes": options}
            for key, name, summary in modes if (options := runtimes(kit, report, key))]


def blockers(report: dict) -> list[str]:
    """What stands in a port's way, in the order docs/PORTING.md works through it, each a sentence to act on."""
    out = []
    code = report["code"]
    if not code["total"]:
        out.append("No functions have been measured yet: finish project setup and choose Check again before porting.")
    if report.get("mode") == "project":
        if problem := (report.get("source") or {}).get("problem"):
            out.append(problem)
        out.append(report["limitations"]["compiles"])
        out.append(report["limitations"]["assets"])
        out.append(report["limitations"]["play"])
    if code.get("unread"):
        out.append(f"{code['unread']} matched functions have no readable C/C++ body: objdiff can also match assembly. "
                   "Check their unit source paths and recover their C before porting.")
    if report["kit"] is None:
        out.append(f"{report['console']} has no port kit yet: no library to build a port on (ROADMAP.md, Ports).")
    if code["open"]:
        out.append(f"{code['open']} functions have no C yet: match them, or write C for the port that needn't match.")
    if code["game_asm"]:
        out.append(f"{code['game_asm']} of the game's own functions are assembly: each needs C for the port, behind "
                   "#ifdef PORT if it can't match.")
    if code["unproven"]:
        out.append(f"{code['unproven']} functions are named like library code the kit replaces, but the app hasn't "
                   "proven they are: they count as the game's own until their SDK signature or assembly is verified.")
    for g in report["graphics"]:
        if g["support"] == "missing":
            out.append(f"The game loads {g['name']} {g['version']} microcode, which the kit doesn't render: its "
                       "commands need adding to the kit's renderer.")
        elif g["support"] == "check":
            out.append(f"The game loads {g['name']} {g['version']} microcode, which the kit renders only in part: try "
                       "the game's own display lists with it first.")
    if report["kit"] and not report["audio"]["library"]:
        out.append(report["audio"]["need"])
    if report["data"].get("checked", True) and report["data"]["symbols"]:
        out.append(f"The C reaches {report['data']['symbols']} data symbols that exist only as addresses in the "
                   "split's assembly: each needs to be C (compile_data), or an asset the kit extracts.")
    if report["addresses"]["literals"]:
        out.append(f"{report['addresses']['functions']} functions write {report['addresses']['literals']} addresses "
                   "as numbers: each needs to be a symbol so the port (and mods) can move it.")
    pictures = report.get("pictures")
    if pictures and pictures["differ"]:
        out.append(f"{pictures['differ']} of {pictures['compared']} pictures the port draws differ from the console's "
                   "(Check pictures): the game runs differently there, in its code, its host or its input.")
    state = report.get("state")
    if state and state["first"]:
        out.append(f"The game's state differs from the console's: {state['sentence']} (Check state, {state['differences']} "
                   f"differences in {state['differing_frames']} of {state['frames']} frames).")
    sound = report.get("sound")
    if sound and sound["first"]:
        out.append(f"The port's sound differs from the console's: {sound['sentence']} (Check sound, {sound['differences']} "
                   f"differences in {sound['sounding']} windows that sound).")
    behaviour = report.get("behaviour")
    if behaviour and behaviour["differs"]:
        out.append(f"{behaviour['differs']} matched functions behave differently from the original once built for "
                   "the port (Check behaviour): each matches, but its C means something else to another compiler. "
                   "compare_behaviour shows one in full.")
    calls = report.get("calls")
    if calls and calls["calls"]:
        worst = calls["kinds"][0]
        out.append(f"{calls['calls']} calls in {calls['functions']} functions disagree with the function they call: "
                   "they match, but only the original compiler sees them right, and a port can behave differently "
                   f"there. Worst first, {worst['calls']} {worst['about']}: {worst['why']}.")
    pc = report.get("pc")
    if pc is None and report.get("mode") != "project":
        out.append("The game's C hasn't been compiled for a PC yet: Compile for PC lists what a port build refuses.")
    elif pc is not None:
        if pc["failed"]:
            out.append(f"{pc['failed']} functions don't compile for a PC: "
                       + "; ".join(f"{k['functions']} {k['kind']}" for k in pc["kinds"] if k["kind"] != "pointer size")
                       + ". Each needs C a current compiler takes, behind #ifdef PORT if it can't match.")
        sizes = next((k for k in pc["kinds"] if k["kind"] == "pointer size"), None)
        if sizes:
            out.append(f"{sizes['functions']} functions cast pointers to and from 32-bit integers: they build for a "
                       "32-bit PC, but a 64-bit one (macOS) loses half of each pointer.")
    link = report.get("link")
    if link and (link["undefined"] or link["duplicates"]):  # what the kit provides isn't in the way
        parts = [f"{g['symbols']} {g['kind']}" for g in link["groups"] if g["kind"] != "kit"]
        if link["duplicates"]:
            parts.append(f"{len(link['duplicates'])} defined twice")
        out.append(f"Linked into one PC program, the C would need {link['undefined']} symbols nothing defines: "
                   + "; ".join(parts) + ". Port readiness lists them by what fixes each"
                   + ("; Fix calls by old names puts the renamed ones right." if any(
                       g["kind"] == "renamed" for g in link["groups"]) else "."))
    assets = report.get("assets")
    if report["kit"] and report["rom_data"]["scanned"] and assets and not assets["written"]:
        out.append(f"The ROM's data has no asset map for the kit's extractor yet ({assets['resources']} resources, "
                   f"{assets['bytes']:,} bytes): Write asset map puts it in the project's {assets['folder']} folder."
                   if not assets.get("was_written") else
                   "The asset map in the project's folder is older than ROM Explorer's scan: write it again.")
    elif report["kit"] and assets and assets["written"]:
        done = assets.get("extracted")
        if done is None or not done["current"]:
            out.append("The asset map hasn't been extracted from your ROM " + ("since it changed" if done else "yet")
                       + ": Extract with Torch runs the kit's extractor and checks every resource against the ROM.")
        elif done["mapped"] < done["total"]:
            out.append(f"{done['total'] - done['mapped']} of {done['total']} resources didn't come out of the "
                       "extractor as the ROM's bytes: " + ", ".join(done["missing"] + done["different"]))
    rom = report["rom_data"]
    if rom["bytes"] and not rom["scanned"]:
        out.append(f"{rom['bytes']:,} bytes of the ROM are outside its code, and ROM Explorer hasn't scanned it: scan "
                   "it to see which are textures, sounds and models, for the kit's extractor.")
    elif rom["unshaped"]:
        out.append(f"ROM Explorer can't yet say what {rom['unshaped']:,} bytes of the ROM are: each needs a shape the "
                   "kit's extractor knows, or a reason the port doesn't need it."
                   + (" Its scan is older than the project's layout: scan again." if rom["stale"] else ""))
    return out


def describe(report: dict) -> str:
    """The report as text, for agents (the `port_readiness` tool)."""
    code = report["code"]
    lines = [f"Port readiness ({report['console']}"
             + (f", kit: {report['kit']['name']})" if report["kit"] else ", no port kit yet)"),
             f"Functions: {code['total']}, {code['c']} in C. Library code the kit replaces: {code['replaced']}; "
             f"library code compiled as it is: {code['native']}; library code the port's glue supplies: "
             f"{code['glue']}; other library code: {code['library_other']}. "
             f"The game's own in assembly: {code['game_asm']}; without C: {code['open']}."]
    if report.get("mode") == "project":
        source = report["source"]
        lines.append(f"Project source: {source['files']} unit files read ({source['inferred']} paths inferred from "
                     "unit names); source bodies are inspected, not recompiled by this report.")
        lines.append(report["limitations"]["library"])
        lines.append(report["limitations"]["data"])
        lines.append(report["limitations"]["addresses"])
    if report["graphics"]:
        lines.append("Graphics microcode: " + ", ".join(
            f"{g['name']}{'.' + g['variant'] if g['variant'] else ''} {g['version']} ({g['support']})"
            for g in report["graphics"]))
    if report["audio"]["library"]:
        lines.append(f"Audio: {report['audio']['need']}")
    for key, title in (("game_asm", "Game functions in assembly"), ("open", "Without C"),
                       ("unproven", "Named like library code, unproven"), ("unread", "Matched without readable C")):
        if report["names"].get(key):
            lines.append(f"{title}: {', '.join(report['names'][key])}")
    if report["data"].get("checked", True) and report["data"]["examples"]:
        lines.append(f"Data symbols by address ({report['data']['symbols']}): {', '.join(report['data']['examples'])}")
    pc = report.get("pc")
    if pc:
        lines.append(f"Compiled for a PC ({pc['target']}): {pc['ok'] + pc['warned']} of {pc['total']} functions "
                     f"compile, {pc['failed']} don't, {pc['warned']} cast pointers to 32-bit integers.")
        lines += [f"- {k['kind']} ({k['functions']}): {', '.join(k['examples'])}" for k in pc["kinds"]]
    if assets := report.get("assets"):
        done = assets.get("extracted")
        lines.append(f"Asset map ({'written' if assets['written'] else 'not written yet'}): {assets['resources']} "
                     "resources, " + ", ".join(f"{g} {b:,} bytes" for g, b in assets["groups"].items())
                     + f"; {assets['unknown']:,} bytes ROM Explorer can't name yet."
                     + (f" Extracted: {done['mapped']} of {done['total']} are the ROM's bytes."
                        if done and done["current"] else ""))
    link = report.get("link")
    if link:
        lines.append(f"Linking for a PC ({link['functions']} functions' objects"
                     + (f", {link['unread']} not compiled yet" if link["unread"] else "")
                     + f"): {link['undefined']} symbols needed and defined nowhere"
                     + (f", {link['provided']} more the kit provides" if link.get("provided") else "")
                     + (f"; {link['zeroed']} pieces of zeroed memory defined by port/src/zeroed_data*.c"
                        if link.get("zeroed") else "") + ".")
        lines += [f"- {g['kind']} ({g['symbols']}, needed by {g['users']} functions): {g['about']}. "
                  + ", ".join(g["examples"]) for g in link["groups"]]
        if link["duplicates"]:
            lines.append("- defined twice: " + ", ".join(f"{d['name']} ({', '.join(d['in'])})"
                                                        for d in link["duplicates"][:12]))
    behaviour = report.get("behaviour")
    if behaviour:
        lines.append(f"Behaviour against the original (Check behaviour, each matched function's first call in "
                     f"{behaviour['settings']['vis']} VIs): {behaviour['same']} the same ("
                     f"{behaviour.get('return_addresses', 0)} of them storing a return address C doesn't have), "
                     f"{behaviour['differs']} differ, "
                     f"{behaviour['not_reached']} not reached, {behaviour['errors']} couldn't run. compare_behaviour "
                     "shows one in full.")
        lines += [f"- {e}" for e in behaviour["examples"]]
    pictures = report.get("pictures")
    if pictures:
        lines.append(f"Pictures against the console (Check pictures, {pictures['compared']} drawn from RAM at the game's own "
                     f"frames): {pictures['exact']} identical, {pictures['shifted']} the same within "
                     f"{pictures['settings']['tolerance']} px, {pictures['differ']} differ, {pictures['missing']} not drawn by one side.")
        lines += [f"- {e}" for e in pictures["examples"]]
    state = report.get("state")
    if state:
        lines.append(f"Game state against the console (Check state, {state['frames']} frames): "
                     + (f"{state['differences']} differences, the first: {state['sentence']}." if state["first"] else "no difference."))
    sound = report.get("sound")
    if sound:
        lines.append(f"Sound against the console (Check sound, {sound['sounding']} quarter seconds that sound): "
                     + (f"{sound['differences']} differences, the first: {sound['sentence']}" if sound["first"] else "no difference."))
    recomp = report.get("recomp")
    if recomp:
        lines.append(f"Recompiled (static recompiler, last run): {recomp['functions']} of the split's functions and "
                     f"{recomp['found']} the split doesn't list, as C in {recomp['files']} files; {recomp['stubs']} set "
                     f"aside as stubs, {recomp['runtime']} for the runtime to provide, {recomp['errors']} compile "
                     "errors.")
        if recomp["stub_examples"]:
            lines.append("- set aside: " + ", ".join(recomp["stub_examples"]))
        if recomp["found_examples"]:
            lines.append("- not in the split: " + ", ".join(recomp["found_examples"]))
    calls = report.get("calls")
    if calls and calls["calls"]:
        lines.append(f"Matched but suspicious, from the last WebAssembly build: {calls['calls']} calls in "
                     f"{calls['functions']} functions disagree with the function they call.")
        lines += [f"- {k['about']} ({k['calls']} calls in {k['functions']} functions; {k['why']}): "
                  + ", ".join(k["examples"]) for k in calls["kinds"]]
    rom = report["rom_data"]
    if rom["scanned"]:
        lines.append("ROM outside code, as ROM Explorer read it: "
                     + ", ".join(f"{kind} {size:,} bytes" for kind, size in rom["kinds"].items()))
    if report["addresses"]["examples"]:
        lines.append(f"Functions with addresses as numbers: {', '.join(report['addresses']['examples'])}")
    lines.append("To do:" if report["blockers"] else "Nothing found in the way of a port.")
    lines += [f"- {b}" for b in report["blockers"]]
    return "\n".join(lines)
