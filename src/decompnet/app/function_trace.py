"""The function trace: which of the game's functions run in each scene (boot, title, menu, gameplay).

The user's own ROM runs headless in the console's reversing emulator (Console.emulator, N64: consoles/n64/emulator)
with an execution breakpoint on every function. Each breakpoint reports once and switches itself off, so the run
goes on at nearly full speed, and at the VI where a scene starts they all switch on again: each function is
reported at its first call in each scene. The result is kept per project, in its database:

- `function_trace`: (address, scene) -> the first VI the function ran in that scene;
- `function_trace_runs`: the settings of the run (scenes, controller script, length), when it ran, and how many
  functions it watched.

What it answers: the code behind what is on screen ("which functions run when the menu is open"), and what to
port or match next ("the functions that run in the first minute"). It is shown beside the function list (a "Runs
at" column and a scene filter), in the Porting tab, in a function's brief and by the get_function_trace tool.

A function is known by its address. Overlays that share an address share a trace; a function the game never calls
in the run is "never reached", which says nothing about whether it is dead (the run only goes where its controller
script takes it).
"""
from __future__ import annotations

import bisect
import json
import re
import time

from ..network import NetworkError

MAX_VIS = 60 * 60 * 5  # five minutes of the game, as watch_in_emulator
MAX_BREAKS = 15000  # the core holds 16,384 breakpoints in all
MAX_SCENES = 30
GAP = 300  # VIs (five seconds): the default scenes are no closer than this
SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS function_trace(project_id INTEGER NOT NULL, address INTEGER NOT NULL,
       scene INTEGER NOT NULL, first_vi INTEGER NOT NULL, PRIMARY KEY(project_id, address, scene))''',
    '''CREATE TABLE IF NOT EXISTS function_trace_runs(project_id INTEGER PRIMARY KEY, at REAL NOT NULL, vis INTEGER,
       input TEXT, scenes TEXT, watched INTEGER, truncated INTEGER, timed_out INTEGER, expansion_pak INTEGER)''',
)


def _store(net, proj):
    store = net.project_store(proj["id"])
    ready = net.__dict__.setdefault("_function_trace_stores", set())
    if proj["id"] not in ready:
        with store.tx() as db:
            for sql in SCHEMA:
                db.execute(sql)
        ready.add(proj["id"])
    return store


def _traceable(net, proj) -> bool:
    """Whether the game can have a trace: a ROM project of a console with a reversing emulator. Others read none,
    and no table is made for them."""
    return net.is_rom(proj) and net.console(proj).emulator is not None


def _project(net, slug: str):
    proj = net.project_row(slug)
    console = net.console(proj)
    if console.emulator is None:
        raise NetworkError(f"{console.name} has no reversing emulator in decompdecomp yet (ROADMAP.md, \"The reversing "
                           "emulator\"): the function trace runs N64 games for now")
    if not net.is_rom(proj):
        raise NetworkError("The function trace runs projects imported from a ROM: this one has no ROM to run")
    return proj, console


# --- scenes -----------------------------------------------------------------------------------------------------

def _input_starts(inputs: str) -> list[int]:
    """The VIs a controller script presses something at (its "vi:BUTTONS" entries)."""
    return sorted({int(m) for m in re.findall(r"(?:^|,)\s*(\d+)\s*:", inputs or "")})


def default_scenes(vis: int, inputs: str = "") -> list[dict]:
    """Scenes when none are given: the first five seconds are the boot, the time before the first press is the
    title or intro, and then a new scene begins at each press at least five seconds after the last start."""
    starts = [0]
    if vis > GAP:
        starts.append(GAP)
    for at in _input_starts(inputs):
        if at < vis and at - starts[-1] >= GAP:
            starts.append(at)
    names = ["boot", "title or intro"] + [f"after the input at VI {s}" for s in starts[2:]]
    return [{"name": names[i], "start": s} for i, s in enumerate(starts)]


def parse_scenes(text: str, vis: int, inputs: str = "") -> list[dict]:
    """Scenes from "boot:0,intro:300,menu:900" (a name, then the VI it starts at); a bare VI is named after it. Empty:
    the defaults. Each starts after the one before and inside the run; the first starts at VI 0 (a "boot" is added
    when it doesn't)."""
    text = (text or "").strip()
    if not text:
        return default_scenes(vis, inputs)
    scenes = []
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        name, _, number = part.rpartition(":")
        if not number.strip().isdigit():
            raise NetworkError(f"Scene {part!r}: write each as name:VI, like boot:0,menu:900 (a VI is 60 a second)")
        scenes.append({"name": name.strip() or f"from VI {number.strip()}", "start": int(number)})
    scenes.sort(key=lambda s: s["start"])
    if scenes[0]["start"] > 0:
        scenes.insert(0, {"name": "boot", "start": 0})
    if len(scenes) > MAX_SCENES:
        raise NetworkError(f"At most {MAX_SCENES} scenes")
    for before, after in zip(scenes, scenes[1:]):
        if after["start"] == before["start"]:
            raise NetworkError(f"Scenes {before['name']!r} and {after['name']!r} start at the same VI {after['start']}")
    if scenes[-1]["start"] >= vis:
        raise NetworkError(f"Scene {scenes[-1]['name']!r} starts at VI {scenes[-1]['start']}, after the run's {vis} VIs")
    names = [s["name"] for s in scenes]
    if len(set(names)) != len(names):
        raise NetworkError("Give each scene its own name")
    return scenes


def scene_of(starts: list[int], vi: int) -> int:
    """The index of the scene a VI falls in."""
    return max(0, bisect.bisect_right(starts, vi) - 1)


# --- the run ----------------------------------------------------------------------------------------------------

def record(net, proj, run, scenes: list[dict], *, vis: int, inputs: str, watched: int, truncated: bool,
           expansion_pak: bool = False) -> dict:
    """Keep a run: each break hit is the first call of that address in the scene its VI falls in. Replaces the
    project's earlier trace."""
    starts = [s["start"] for s in scenes]
    first: dict[tuple[int, int], int] = {}
    for hit in run.hits:
        if hit.kind != "break":
            continue
        key = (hit.pc, scene_of(starts, hit.vi))
        if key not in first or hit.vi < first[key]:
            first[key] = hit.vi
    store = _store(net, proj)
    with store.tx() as db:
        db.execute("DELETE FROM function_trace WHERE project_id=?", (proj["id"],))
        db.executemany("INSERT INTO function_trace(project_id,address,scene,first_vi) VALUES(?,?,?,?)",
                       [(proj["id"], a, s, vi) for (a, s), vi in first.items()])
        db.execute("INSERT OR REPLACE INTO function_trace_runs(project_id,at,vis,input,scenes,watched,truncated,"
                   "timed_out,expansion_pak) VALUES(?,?,?,?,?,?,?,?,?)",
                   (proj["id"], time.time(), vis, inputs, json.dumps(scenes), watched, int(truncated),
                    int(bool(run.timed_out)), int(bool(expansion_pak))))
    return report(net, proj["slug"])


def run_trace(net, slug: str, vis: int = 3600, input: str = "", scenes: str = "", expansion_pak: bool = False,
              log=print) -> dict:
    """Run the game with a break on each of its functions and keep which ran in which scene. A job: Stop ends the
    run and keeps nothing (a trace of half a run would say the rest never ran)."""
    import threading

    from .analysis_image import original_path
    with net.progress.view():
        proj, console = _project(net, slug)
        cfg = net.cfg(proj)
        rom = original_path(proj, cfg)
        rows = net.project_store(proj["id"]).all(
            "SELECT DISTINCT vram FROM functions WHERE project_id=? AND gone_mark IS NULL AND vram IS NOT NULL "
            "ORDER BY vram", proj["id"])
    vis = int(vis)
    if not 60 <= vis <= MAX_VIS:
        raise NetworkError(f"Run the game for 60 to {MAX_VIS:,} VIs (one second to five minutes, 60 a second)")
    inputs = (input or "").strip()[:20000]
    plan = parse_scenes(scenes, vis, inputs)
    if not rom.is_file():
        raise NetworkError(f"the game's ROM isn't at {rom} any more: import it again to run it")
    addresses = [r["vram"] for r in rows]
    if not addresses:
        raise NetworkError("This project has no functions to trace yet")
    truncated = len(addresses) > MAX_BREAKS
    addresses = addresses[:MAX_BREAKS]
    stop = getattr(log, "cancel_event", None) or threading.Event()
    log(f"Running the game for {vis:,} VIs with a break on {len(addresses):,} functions, in {len(plan)} scenes: "
        + ", ".join(f"{s['name']} (VI {s['start']})" for s in plan)
        + (f". Only the first {MAX_BREAKS:,} by address are watched." if truncated else "."))
    result = console.emulator.run(
        rom, vis, inputs=inputs, breaks=addresses, first_only=True, scenes=[s["start"] for s in plan[1:]],
        max_hits=len(addresses) * len(plan) + 16, expansion_pak=bool(expansion_pak), timeout=3000, stop=stop.is_set)
    if result.errors and not any(h.kind == "break" for h in result.hits):
        raise NetworkError("The emulator reported: " + "; ".join(e for e in result.errors[:3]
                                                                if not e.startswith("core: Unable to open rom database")))
    done = record(net, proj, result, plan, vis=vis, inputs=inputs, watched=len(addresses), truncated=truncated,
                  expansion_pak=expansion_pak)
    log(f"{done['reached']:,} of {done['watched']:,} functions ran"
        + (" (the run was cut short: it took too long)" if result.timed_out else "") + ".")
    return done


# --- what was kept -----------------------------------------------------------------------------------------------

def _saved(net, proj):
    store = _store(net, proj)
    run = store.one("SELECT * FROM function_trace_runs WHERE project_id=?", proj["id"])
    return store, run


def report(net, slug: str) -> dict:
    """The saved trace's summary: its settings and, for each scene, how many functions ran in it, how many of those
    are still to do, and how many ran there first. {"ran": False} when there is none."""
    proj = net.project_row(slug)
    if not _traceable(net, proj):
        return {"ran": False}
    store, run = _saved(net, proj)
    if run is None:
        return {"ran": False}
    scenes = json.loads(run["scenes"])
    rows = store.all(
        "SELECT t.scene, t.address, t.first_vi, COALESCE(MIN(f.status),'') AS status FROM function_trace t "
        "LEFT JOIN functions f ON f.project_id=t.project_id AND f.vram=t.address AND f.gone_mark IS NULL "
        "WHERE t.project_id=? GROUP BY t.scene, t.address", proj["id"])
    earliest: dict[int, int] = {}
    for r in rows:
        earliest[r["address"]] = min(earliest.get(r["address"], r["scene"]), r["scene"])
    for i, scene in enumerate(scenes):
        scene["index"] = i
        scene["end"] = scenes[i + 1]["start"] if i + 1 < len(scenes) else run["vis"]
        here = [r for r in rows if r["scene"] == i]
        scene["functions"] = len(here)
        scene["open"] = sum(1 for r in here if r["status"] != "matched")
        scene["first_here"] = sum(1 for r in here if earliest[r["address"]] == i)
        scene["open_first_here"] = sum(1 for r in here if earliest[r["address"]] == i and r["status"] != "matched")
    return {"ran": True, "at": run["at"], "vis": run["vis"], "input": run["input"] or "", "scenes": scenes,
            "watched": run["watched"], "reached": len(earliest), "truncated": bool(run["truncated"]),
            "timed_out": bool(run["timed_out"]), "expansion_pak": bool(run["expansion_pak"])}


def by_address(net, slug: str) -> dict:
    """{address: [scene mask, first VI]} for the function list: bit i of the mask is scene i; the VI is the first the
    function ran at in any scene. Empty when there is no trace."""
    proj = net.project_row(slug)
    if not _traceable(net, proj):
        return {}
    store, run = _saved(net, proj)
    if run is None:
        return {}
    out: dict[int, list[int]] = {}
    for r in store.all("SELECT address, scene, first_vi FROM function_trace WHERE project_id=?", proj["id"]):
        entry = out.setdefault(r["address"], [0, r["first_vi"]])
        entry[0] |= 1 << r["scene"]
        entry[1] = min(entry[1], r["first_vi"])
    return out


def view(net, slug: str) -> dict:
    """What the app's GUI reads: the summary and each traced function's scenes."""
    summary = report(net, slug)
    if not summary["ran"]:
        return summary
    return {**summary, "functions": {str(a): v for a, v in by_address(net, slug).items()}}


def clear(net, slug: str) -> None:
    proj = net.project_row(slug)
    store = _store(net, proj)
    with store.tx() as db:
        db.execute("DELETE FROM function_trace WHERE project_id=?", (proj["id"],))
        db.execute("DELETE FROM function_trace_runs WHERE project_id=?", (proj["id"],))


def _vi_time(vi: int) -> str:
    seconds = vi / 60
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.1f} min"


def describe(net, slug: str, scene: str = "", status: str = "open", limit: int = 40) -> str:
    """The trace as text for an agent: without a scene, each scene and how many functions ran in it; with one (its
    name or number), the functions that ran in it, the ones that run earliest first, by default only those still to do."""
    proj = net.project_row(slug)
    summary = report(net, slug)
    if not summary["ran"]:
        raise NetworkError("No function trace has been recorded for this game yet. In the app: Porting, Function trace, "
                           "Trace functions (it runs the game in the reversing emulator for a minute or so).")
    scenes = summary["scenes"]
    head = (f"Function trace: {summary['reached']:,} of {summary['watched']:,} functions ran in the first "
            f"{summary['vis']:,} VIs ({_vi_time(summary['vis'])})"
            + (f", with the controller script {summary['input']!r}" if summary["input"] else ", with no controller input")
            + (" (cut short: it took too long)" if summary["timed_out"] else "") + ".")
    if not scene:
        lines = [head, "Scene: functions that ran in it (still to do; first seen there, still to do)"]
        for s in scenes:
            lines.append(f"- {s['index'] + 1}. {s['name']} (VI {s['start']} to {s['end']}, "
                         f"{_vi_time(s['start'])} to {_vi_time(s['end'])}): {s['functions']:,} "
                         f"({s['open']:,} to do; {s['first_here']:,} first seen there, {s['open_first_here']:,} to do)")
        lines.append("Call again with scene=<name or number> for its functions. Functions that ran in no scene are "
                     "not reached by this run's input: that doesn't make them dead.")
        return "\n".join(lines)
    wanted = _find_scene(scenes, scene)
    if status not in ("open", "matched", "all"):
        raise NetworkError("status is open, matched or all")
    limit = max(1, min(int(limit), 500))
    store = net.project_store(proj["id"])
    rows = store.all(
        "SELECT f.name, f.vram, f.n_insns, f.status, f.best_score, t.first_vi, "
        "(SELECT MIN(scene) FROM function_trace WHERE project_id=t.project_id AND address=t.address) AS earliest "
        "FROM function_trace t JOIN functions f ON f.project_id=t.project_id AND f.vram=t.address AND f.gone_mark IS NULL "
        "WHERE t.project_id=? AND t.scene=? ORDER BY t.first_vi, f.vram", proj["id"], wanted["index"])
    shown = [r for r in rows if status == "all" or (r["status"] == "matched") == (status == "matched")]
    kind = {"open": "still-to-do ", "matched": "matched ", "all": ""}[status]
    lines = [f"{wanted['name']} (VI {wanted['start']} to {wanted['end']}): {len(shown):,} {kind}functions ran in it, "
             "earliest first."]
    for r in shown[:limit]:
        new = "" if r["earliest"] != wanted["index"] else ", first seen here"
        lines.append(f"- {r['name']} @0x{r['vram']:08X}: {r['n_insns']} insns, {r['status']}"
                     + (f", best score {r['best_score']}" if r["best_score"] is not None else "")
                     + f", first ran at VI {r['first_vi']}{new}")
    if len(shown) > limit:
        lines.append(f"... {len(shown) - limit:,} more (raise limit, up to 500)")
    return "\n".join(lines)


def _find_scene(scenes: list[dict], text) -> dict:
    text = str(text).strip()
    if text.isdigit() and 1 <= int(text) <= len(scenes):
        return scenes[int(text) - 1]
    for s in scenes:
        if s["name"].lower() == text.lower():
            return s
    raise NetworkError(f"No scene {text!r}: the scenes are " + ", ".join(f"{s['index'] + 1} {s['name']}" for s in scenes))


def brief_lines(net, proj, fn) -> list[str]:
    """A function's brief line: the scenes it ran in. Nothing when the game was never traced (or the function has no
    address in the run)."""
    if fn["vram"] is None or not _traceable(net, proj):
        return []
    store, run = _saved(net, proj)
    if run is None:
        return []
    rows = store.all("SELECT scene, first_vi FROM function_trace WHERE project_id=? AND address=? ORDER BY scene",
                     proj["id"], fn["vram"])
    scenes = json.loads(run["scenes"])
    if not rows:
        return ["", f"### Runs at\nNot reached in the traced run ({_vi_time(run['vis'])} of the game"
                    + (f", input {run['input']!r}" if run["input"] else ", no input")
                    + "): not in " + ", ".join(s["name"] for s in scenes) + "."]
    first = rows[0]
    return ["", "### Runs at",
            f"Runs in {', '.join(scenes[r['scene']]['name'] for r in rows)}; first at VI {first['first_vi']} "
            f"({_vi_time(first['first_vi'])} into the game). Code that runs early is what the player sees first."]
