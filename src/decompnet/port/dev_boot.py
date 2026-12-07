"""A dev boot for a port (docs/PORTING.md, "Dev boot"): start the game straight into a chosen state, gameplay say,
skipping its menus, so a test or a lockstep comparison reaches the state in seconds and the same way every run.

How a community port did it: the boot loop's menu-overlay entry was made to jump to the function that builds the
gameplay state, after writing the settings the menus would have written. That is per-game knowledge, so an agent
finds it (app/dev_boot_agents.py) and records a *recipe*, data kept in the project (`port/dev-boot.json`: addresses
and values, no game bytes, and no change to the build setup or the game's C):

    {"state": "gameplay",
     "redirect": {"from": "0x80123450", "to": "0x80145670"},        # a call to FROM through a pointer goes to TO
     "writes": [{"address": "0x800F1230", "size": 4, "value": "0x00000003", "at": 120}],   # settings, at a retrace
     "inputs": "",                                                    # a controller script, if the state needs one
     "reach": {"vi": 600, "checks": [{"address": "0x800F1234", "size": 4, "equals": "0x00000002"}]},
     "note": "what the agent found"}

The port's host reads it as a script (`PORT_DEV_BOOT=FILE`, host.c `dev_boot_*`): `W vi address size value` writes
a big-endian value into the game's RAM when the game reaches that retrace, `R from to` makes a call through a
function pointer to `from` go to `to` (a thread's entry, an overlay entry the boot loop calls by pointer; a direct
call in the game's C isn't reached, so the entry to redirect must be one called through a pointer).

A recipe is accepted only when a run with it reaches the state (`judge`): the port, started with the recipe, has
every `reach.checks` word at its gameplay value at retrace `reach.vi` and still at `reach.vi + HOLD` (the state is
held, not a flash), and the same port started without it does not (so the recipe, not the title screen's idle loop,
did it). The checks are the RAM evidence the agent found in the real game (watch_in_emulator's writes of the game's
mode variable); a run is the headless port (port/frame_compare.run_port), which writes the game's RAM at a retrace.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..network import NetworkError

FILE = "port/dev-boot.json"  # in the project's folder: addresses and values only, so it can be shared like the rest of a decomp
HOLD = 120  # retraces the state must still hold after `reach.vi`
MAX_VI = 36000  # ten minutes of a 60 Hz game: past it the "dev" boot isn't one
MAX_WRITES = 64
KEEP_TRIES = 5
ADDRESS = re.compile(r"^(0x)?[0-9a-fA-F]{8}$")


def _address(value, what: str) -> int:
    text = str(value).strip()
    if not ADDRESS.match(text):
        raise NetworkError(f"{what}: `{value}` isn't an address; give 8 hex digits such as 0x80123450.")
    number = int(text, 16)
    if not 0x80000000 <= number < 0x80800000:
        raise NetworkError(f"{what}: {number:08X} isn't in the game's RAM (0x80000000 to 0x807FFFFF; a KSEG0 address).")
    return number


def _number(value, what: str, size: int) -> int:
    try:
        number = int(str(value).strip(), 0)
    except ValueError:
        raise NetworkError(f"{what}: `{value}` isn't a number; give hex such as 0x2.") from None
    if not 0 <= number < 1 << (8 * size):
        raise NetworkError(f"{what}: {value} doesn't fit in {size} byte{'s' if size != 1 else ''}.")
    return number


def _size(value, what: str) -> int:
    if value not in (1, 2, 4):
        raise NetworkError(f"{what}: size is 1, 2 or 4 bytes, not `{value}`.")
    return int(value)


def parse(data) -> dict:
    """A recipe in its canonical form (hex strings, sorted writes), or a NetworkError saying what to fix."""
    if not isinstance(data, dict):
        raise NetworkError("A dev boot recipe is an object: {state, redirect, writes, reach, note}.")
    redirect = data.get("redirect")
    if redirect:
        if not isinstance(redirect, dict):
            raise NetworkError('redirect is {"from": address, "to": address}.')
        redirect = {"from": f"0x{_address(redirect.get('from'), 'redirect.from'):08X}",
                    "to": f"0x{_address(redirect.get('to'), 'redirect.to'):08X}"}
        if redirect["from"] == redirect["to"]:
            raise NetworkError("redirect.from and redirect.to are the same address: nothing would change.")
    writes = []
    raw = data.get("writes") or []
    if not isinstance(raw, list) or len(raw) > MAX_WRITES:
        raise NetworkError(f"writes is a list of at most {MAX_WRITES} {{address, size, value, at}}.")
    for n, w in enumerate(raw, 1):
        if not isinstance(w, dict):
            raise NetworkError(f"writes[{n}] is {{address, size, value, at}}.")
        size = _size(w.get("size", 4), f"writes[{n}]")
        at = int(w.get("at", 0) or 0)
        if not 0 <= at <= MAX_VI:
            raise NetworkError(f"writes[{n}].at is a retrace from 0 to {MAX_VI}.")
        writes.append({"address": f"0x{_address(w.get('address'), f'writes[{n}].address'):08X}", "size": size,
                       "value": f"0x{_number(w.get('value'), f'writes[{n}].value', size):0{2 * size}X}", "at": at})
    if not redirect and not writes:
        raise NetworkError("A recipe with no redirect and no writes starts the game as it always does: give the "
                           "entry to redirect, the settings to write, or both.")
    reach = data.get("reach")
    if not isinstance(reach, dict):
        raise NetworkError('reach says how a run shows the state: {"vi": retrace, "checks": [{address, size, equals}]}.')
    vi = int(reach.get("vi", 0) or 0)
    if not 1 <= vi <= MAX_VI:
        raise NetworkError(f"reach.vi is the retrace to look at, 1 to {MAX_VI}.")
    checks = []
    for n, c in enumerate(reach.get("checks") or [], 1):
        if not isinstance(c, dict):
            raise NetworkError(f"reach.checks[{n}] is {{address, size, equals, mask}}.")
        size = _size(c.get("size", 4), f"reach.checks[{n}]")
        entry = {"address": f"0x{_address(c.get('address'), f'reach.checks[{n}].address'):08X}", "size": size,
                 "equals": f"0x{_number(c.get('equals'), f'reach.checks[{n}].equals', size):0{2 * size}X}"}
        if c.get("mask") is not None:
            entry["mask"] = f"0x{_number(c['mask'], f'reach.checks[{n}].mask', size):0{2 * size}X}"
        checks.append(entry)
    if not checks:
        raise NetworkError("reach.checks is empty: name at least one word of the game's RAM that holds the state "
                           "(the game's mode variable, found with watch_in_emulator).")
    inputs = str(data.get("inputs") or "")[:2000]
    return {"state": str(data.get("state") or "gameplay")[:60], "redirect": redirect or None, "writes": writes,
            "inputs": inputs, "reach": {"vi": vi, "checks": checks}, "note": str(data.get("note") or "")[:2000]}


def script(recipe: dict) -> str:
    """The recipe as the port host's script (host.c dev_boot_load): one directive a line, hex, `#` comments."""
    lines = [f"# dev boot: {recipe['state']}"]
    if recipe.get("redirect"):
        lines.append(f"R {recipe['redirect']['from'][2:]} {recipe['redirect']['to'][2:]}")
    for w in sorted(recipe["writes"], key=lambda w: w["at"]):
        lines.append(f"W {w['at']} {w['address'][2:]} {w['size']} {w['value'][2:]}")
    return "\n".join(lines) + "\n"


def emulator_start(recipe: dict) -> tuple[dict[int, int], list[tuple[int, int, int, int]]]:
    """The recipe for the reference emulator (frontend.c EMU_PATCH and EMU_WRITES): ({address: code word}, [(retrace,
    address, size, value)]). The port redirects a call through a function pointer to `from`; the emulator has no
    pointer to follow, so the entry's first instruction becomes `j to` (its delay slot a nop), held in RDRAM like the
    lockstep patch, which sends direct calls too: a game that calls the entry directly leaves the menus in the
    emulator and not in the port (docs/PORTING.md). The settings are written at the same retrace numbers; the two
    sides' retrace counts can differ by the lockstep offset."""
    patches: dict[int, int] = {}
    if recipe.get("redirect"):
        start, target = int(recipe["redirect"]["from"], 16), int(recipe["redirect"]["to"], 16)
        patches[start] = 0x08000000 | (target >> 2 & 0x03FFFFFF)  # j target
        patches[start + 4] = 0  # nop
    writes = [(w["at"], int(w["address"], 16), w["size"], int(w["value"], 16))
              for w in sorted(recipe["writes"], key=lambda w: w["at"])]
    return patches, writes


def holds(dump: bytes, checks: list[dict]) -> list[dict]:
    """Each check against a RAM dump (the game's 8 MB from 0x80000000, big-endian): {check, value, ok}."""
    out = []
    for c in checks:
        at, size = int(c["address"], 16) - 0x80000000, c["size"]
        if at + size > len(dump):
            out.append({"check": c, "value": None, "ok": False})
            continue
        value = int.from_bytes(dump[at:at + size], "big")
        mask = int(c["mask"], 16) if c.get("mask") else (1 << 8 * size) - 1
        out.append({"check": c, "value": f"0x{value:0{2 * size}X}", "ok": value & mask == int(c["equals"], 16) & mask})
    return out


def judge(recipe: dict, run) -> dict:
    """Whether the recipe reaches its state. `run(script_text_or_None, inputs, points)` runs the port and returns the
    RAM dump bytes at each retrace of `points` it reached ({vi: bytes}). Accepted when the run with the recipe has
    every check at `reach.vi` and at `reach.vi + HOLD`, and the run without it doesn't have them all at `reach.vi`."""
    vi = recipe["reach"]["vi"]
    checks = recipe["reach"]["checks"]
    got = run(script(recipe), recipe["inputs"], [vi, vi + HOLD])
    verdict = {"vi": vi, "at": int(time.time()), "status": "rejected"}
    missing = [p for p in (vi, vi + HOLD) if p not in got]
    if missing:
        verdict["reason"] = ("the port with the recipe didn't reach retrace "
                             f"{missing[0]}: it stopped or crashed first (see the port's log)")
        return verdict
    first, held = holds(got[vi], checks), holds(got[vi + HOLD], checks)
    verdict["checked"] = first
    if not all(r["ok"] for r in first):
        verdict["reason"] = f"at retrace {vi} the game's RAM isn't in the state: " + _differences(first)
        return verdict
    if not all(r["ok"] for r in held):
        verdict["reason"] = (f"the state was there at retrace {vi} but gone {HOLD} retraces later: " + _differences(held))
        return verdict
    base = run(None, "", [vi]).get(vi)
    if base is None:
        verdict["reason"] = "the port without the recipe didn't reach that retrace, so the recipe can't be compared"
        return verdict
    verdict["baseline_reached"] = all(r["ok"] for r in holds(base, checks))
    if verdict["baseline_reached"]:
        verdict["reason"] = (f"the game is already in that state at retrace {vi} without the recipe: the checks don't "
                             "tell gameplay from the menus; check a word that differs (or a later retrace)")
        return verdict
    verdict["status"] = "accepted"
    return verdict


def _differences(results: list[dict]) -> str:
    return "; ".join(f"{r['check']['address']} is {r['value']}, wanted {r['check']['equals']}"
                     for r in results if not r["ok"])[:600]


def _path(proj) -> Path:
    return Path(proj["root"]) / FILE


def read(net, slug: str) -> dict:
    """{"recipe": the accepted recipe or None, "verdict": its verdict, "tries": the last tries, newest first}."""
    with net.progress.view():
        proj = net._project(slug)
    try:
        saved = json.loads(_path(proj).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {"recipe": saved.get("recipe"), "verdict": saved.get("verdict"), "tries": saved.get("tries") or []}


def _write(net, slug: str, saved: dict) -> None:
    with net.progress.view():
        proj = net._project(slug)
    target = _path(proj)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)


def store(net, slug: str, recipe: dict, verdict: dict) -> dict:
    """Keep a judged try: an accepted one becomes the project's recipe, every try is listed (the last KEEP_TRIES)."""
    saved = read(net, slug)
    tries = [{"recipe": recipe, "verdict": verdict}] + saved["tries"]
    out = {"recipe": saved["recipe"], "verdict": saved["verdict"], "tries": tries[:KEEP_TRIES]}
    if verdict["status"] == "accepted":
        out["recipe"], out["verdict"] = recipe, verdict
    _write(net, slug, out)
    return out


def forget(net, slug: str) -> None:
    saved = read(net, slug)
    _write(net, slug, {"recipe": None, "verdict": None, "tries": saved["tries"]})


def summary(saved: dict) -> str:
    recipe = saved["recipe"]
    if not recipe:
        return "No dev boot is recorded for this game."
    parts = [f"state {recipe['state']}"]
    if recipe.get("redirect"):
        parts.append(f"calls to {recipe['redirect']['from']} go to {recipe['redirect']['to']}")
    if recipe["writes"]:
        parts.append(f"{len(recipe['writes'])} setting{'s' if len(recipe['writes']) != 1 else ''} written")
    return f"A dev boot is recorded: {', '.join(parts)}; reaches its state by retrace {recipe['reach']['vi']}."


def environment(net, slug: str, folder: Path) -> dict[str, str]:
    """The environment that starts the port with the accepted recipe (Play, the emulator comparisons); the script is
    written into `folder`, beside the program. A NetworkError when the game has no accepted recipe."""
    recipe = read(net, slug)["recipe"]
    if not recipe:
        raise NetworkError("This game has no dev boot yet: Porting → Dev boot → Find the dev boot starts an agent that "
                           "finds one and records it once a run proves it reaches gameplay.")
    path = Path(folder) / "dev-boot.txt"
    path.write_text(script(recipe), encoding="utf-8")
    return {"PORT_DEV_BOOT": str(path)}


def for_checks(net, slug: str, folder: Path) -> dict:
    """The accepted recipe made ready for the emulator comparisons (Check pictures, state and sound; frame_compare.run_both
    `dev_boot`): {"patches", "writes"} for the emulator and {"env"} for the port, whose script is written into `folder`."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    env = environment(net, slug, folder)
    patches, writes = emulator_start(read(net, slug)["recipe"])
    return {"patches": patches, "writes": writes, "env": env}


def program_run(net, slug: str, log=print):
    """A `run` for `judge`: builds the port as Play does, then starts it headless in a scratch folder beside the
    program, with the given script (None: the port as it always starts), and returns the dumps it wrote."""
    from ..port import frame_compare
    from .wasm import build, play

    repo, cfg, rom = play.game(net, slug)
    program = build.build(repo, console=cfg.get("platform", "n64"), log=log, runtime_image=rom,
                          **play.inputs(net, slug, log))
    work = program.parent / "dev-boot"
    work.mkdir(exist_ok=True)

    def run(text, inputs, points):
        env = {"PORT_SAVE": str(work / "game.eep"), "PORT_SRAM": str(work / "game.sra"),
               "PORT_FLASH": str(work / "game.fla")}
        if memory := (cfg.get("rom") or {}).get("memory_size"):
            env["PORT_MEMSIZE"] = str(memory)
        if text is not None:
            (work / "dev-boot.txt").write_text(text, encoding="utf-8")
            env["PORT_DEV_BOOT"] = str(work / "dev-boot.txt")
        for name in ("game.eep", "game.sra", "game.fla"):  # every run starts from no save, so both runs are alike
            (work / name).unlink(missing_ok=True)
        dumps = frame_compare.run_port(program, rom, list(points), inputs, work, extra_env=env)
        return {n: p.read_bytes() for n, p in dumps.items()}

    return run


def record(net, slug: str, data, log=print, *, run=None) -> str:
    """Judge an agent's recipe and keep the try; the text says whether it was accepted and why not."""
    recipe = parse(data)
    with net.progress.view():
        proj = net._project(slug)
        if net.console(proj).port_kit is None:
            raise NetworkError("This console has no port kit yet, so there is no port to boot (ROADMAP.md, Ports).")
    verdict = judge(recipe, run or program_run(net, slug, log))
    store(net, slug, recipe, verdict)
    if verdict["status"] == "accepted":
        return (f"Accepted: with the recipe the port is in the state at retrace {verdict['vi']} and still {HOLD} "
                "retraces later, and without it the game isn't. It is the project's dev boot now; Play and the "
                "emulator runs can start with it.")
    return f"Not accepted: {verdict['reason']}. Nothing was recorded as the dev boot; get_dev_boot lists your tries."


def retest(net, slug: str, log=print, *, run=None) -> dict:
    """Run the accepted recipe again (a rebuild changes the port, a game's menus move): the verdict is kept, and a
    recipe that no longer reaches its state is dropped as the project's dev boot but stays among the tries."""
    saved = read(net, slug)
    if not saved["recipe"]:
        raise NetworkError("There is no dev boot to test: Find the dev boot starts an agent that records one.")
    verdict = judge(saved["recipe"], run or program_run(net, slug, log))
    store(net, slug, saved["recipe"], verdict)
    if verdict["status"] != "accepted":
        forget(net, slug)
        log(f"The dev boot no longer reaches its state: {verdict['reason']}. It is dropped; find it again.")
    else:
        log(f"The dev boot still reaches its state at retrace {verdict['vi']}.")
    return {"status": verdict["status"], "reason": verdict.get("reason", "")}
