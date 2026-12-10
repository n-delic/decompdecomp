"""Agents that iteratively script controller inputs to play through a game (menus, levels, ending).

Instead of guessing inputs blindly from pixels, these agents read the game's polished RAM globals
(`list_polished_globals`), inspect game logic (`get_function`, `get_context`), run controller scripts headless on the
port or reference emulator (`test_controller_script`), observe exact RAM variable changes at chosen retraces (VIs),
and checkpoint each verified milestone (`record_playthrough_milestone`) with concrete RAM assertions.

Playthrough scripts are pure data (`build/playthrough/script.json`): these agents never edit the game's C or build.
"""

from __future__ import annotations

import json
import threading

from ..network import NetworkError
from ..port import playthrough

TASK = "playthrough"
TOOLS = frozenset({
    "project_info", "get_playthrough", "list_polished_globals",
    "test_controller_script", "record_playthrough_milestone", "capture_playthrough_frames",
    "save_playthrough_note", "report_visual_issue",
    "get_function", "get_callers", "get_context", "read_data",
    "resolve_addresses", "watch_in_emulator", "guide", "probe_input_effect",
})
REQUIRED = frozenset({
    "project_info", "get_playthrough", "list_polished_globals",
    "test_controller_script", "record_playthrough_milestone",
})
PROMPT = (
    "You are a decompdecomp helper scripting controller inputs to play through {title}, a game the user owns. "
    "The game's code is private: never publish it.\n"
    "Workflow:\n"
    "1. Call get_playthrough() to see the saved script, verified milestones, the NEXT GOAL and the BLOCKED list from "
    "earlier sessions. Continue from the goal; don't retry what is blocked unless you have a new idea.\n"
    "2. Find the state variables. list_polished_globals(query='menu state title level player') takes space-separated "
    "keywords (OR search): 1-2 calls, not many. To learn what a button does, use "
    "probe_input_effect(inputs, button, at_vi): it runs the game with and without that press and names the RAM that "
    "changed. That finds the menu/level variables faster than reading code; read callers with get_function only for "
    "exact enum constants.\n"
    "3. Extend the controller script. Start `inputs` with `SAVED` instead of repeating the saved script every call: "
    "`\"SAVED\"` runs the saved script as-is, `\"SAVED,4000:A,4015:\"` or `\"SAVED,+100:A,+15:\"` appends to it, and "
    "`\"SAVED@2000,2100:START,2115:\"` keeps saved inputs up to VI 2000 and branches from there. Plain entries are "
    "numeric VIs in ascending order, e.g. `\"120:START,150:,240:A+SX=60,270:\"` (the number before `:` is the VI when "
    "those buttons start being held; an empty right-hand side releases all; buttons: A B Z START L R UP DOWN LEFT "
    "RIGHT CU CD CL CR, stick SX=n SY=n, n -80..80; never write literal `vi:`). Prefer CONDITIONAL entries over guessed "
    "timings: `until(gMenuState==2;max=600):A` waits for the RAM check to hold (the first VI where it does), and "
    "`+30:` means 30 VIs after the previous entry. The app resolves them to absolute VIs and shows them to you; the "
    "saved script is always the absolute one. Run test_controller_script(inputs, sample_vis, watch_globals, target) to "
    "observe RAM at sampled VIs; `sample_range='100-400/20'` adds evenly spaced samples. Its report lists RAM activity "
    "between samples and warns when the game looks frozen or stuck: when it does, change the input, don't take screenshots.\n"
    "4. Use target='emulator' (the reference emulator: fast, headless, exact) for RAM and timing work, and "
    "target='port' to check the port's behaviour and its frames. Record GRANULAR milestones — checkpoint every "
    "distinct screen or gameplay step (e.g. past boot/Controller Pak dialog, title screen, main menu, mode/character "
    "select, level/minigame loaded, first objective/area, boss, ending) rather than waiting for one huge jump. Call "
    "record_playthrough_milestone(name, inputs, vi, checks, note=..., final=..., cross_check=true) with concrete RAM "
    "assertions (`[{{\"symbol\": \"gLevelId\", \"op\": \"==\", \"value\": 1}}]`) on a SETTLED state (a menu "
    "that has stopped moving). Each accepted milestone automatically saves a screenshot at that VI. It runs the check "
    "twice and refuses values that differ between runs; cross_check also runs the other target and records a mismatch "
    "(a port bug lead) without refusing. Only milestones whose checks pass are saved.\n"
    "5. Screenshots cost context: use capture_playthrough_frames sparingly, with `from_vi` to skip logos, few tiles "
    "(count 4, cols 2), mainly to look for visual faults (log them with report_visual_issue(title, description, vi, "
    "severity=...)). RAM tells you where the game is; frames only tell you how it looks.\n"
    "6. Keep notes by kind with save_playthrough_note(note, kind): `timing` (waits that work), `input` (button bits, "
    "which button does what), `state` (variable meanings, level ids), `softlock` (ALWAYS log a `softlock` note "
    "whenever the game looks frozen or hung, naming the VI and triggering input), `mismatch` (port vs emulator "
    "divergence, including when the port freezes where the emulator continues), `blocked` (a milestone you gave up "
    "on, and why), `goal` (the ONE next goal; it replaces the last), `dead_end` (ONLY when EVERY route is exhausted "
    "and no controller-only path can advance further — saving `dead_end` stops this agent cleanly so it doesn't waste "
    "tokens). If the port freezes, cross-check the same script "
    "on `target='emulator'` right away: if only the port freezes, log `softlock` + `mismatch` and continue scripting "
    "on `target='emulator'` (never spend sessions debugging C allocator/engine internals — you cannot edit code). Give "
    "a milestone up after about 5 failed attempts: save a `blocked` note and move to something else.\n"
    "Never edit the game's C or build files. Build on the previously saved script so every milestone stays verified. "
    "You run autonomously in the background with no interactive user chat: NEVER pause to ask the user a question or "
    "save a `goal` note saying you are waiting on the user. Always pick the most promising next action yourself (e.g. "
    "pursue entering playable gameplay or exploring another menu/level). "
    "Work through up to {count} milestones this session. Before you end, save a `goal` note saying exactly what to "
    "do next and from which VI; the app continues in the next session. Set `final=true` only when the full "
    "playthrough goal is reached."
)

MAX_MILESTONE_FAILURES = 5  # refused attempts at one milestone before the agent is told to log it as blocked
_failures: dict[tuple, int] = {}

WAIT = 90  # seconds a tool call waits for a headless run before returning "still running"
SESSION_TOOL_LIMIT = 250
SESSION_CHAR_LIMIT = 500_000
DEFAULT_PER_SESSION = 12
_jobs: dict[tuple, dict] = {}
_lock = threading.Lock()


def _project(net, slug: str):
    proj = net.project_row(slug)
    if not net.is_rom(proj):
        raise NetworkError("Playthrough scripting is for ROM projects.")
    console = net.console(proj)
    if console.port_kit is None and getattr(console, "emulator", None) is None:
        raise NetworkError(f"{console.name} has neither a port kit nor a reference emulator yet.")
    return proj


def configure(net, slug, options, count):
    if options.get("task") != TASK:
        return options
    with net.progress.view():
        _project(net, slug)
    out = dict(options)
    new_name = str(out.pop("playthrough_new_name", "") or "").strip()
    base_id = str(out.pop("playthrough_base_id", "") or "").strip()
    use_dev_boot = bool(out.pop("playthrough_dev_boot", False))
    if new_name or out.get("playthrough_id") == "__new__":
        if not new_name:
            existing = playthrough.list_playthroughs(net, slug)
            new_name = f"Playthrough {len(existing) + 1}"
        created = playthrough.create(net, slug, new_name, base_id=base_id, dev_boot=use_dev_boot)
        pid = created["id"]
    else:
        pid = str(out.get("playthrough_id") or playthrough.DEFAULT_ID).strip() or playthrough.DEFAULT_ID
    if playthrough.read(net, slug, pid)["complete"]:
        raise ValueError(
            f"Playthrough `{pid}` is already marked complete. Reset it or create a new playthrough instead."
        )
    out["playthrough_id"] = pid
    out.setdefault("compact_context", True)
    out.setdefault("session_tool_limit", SESSION_TOOL_LIMIT)
    out.setdefault("session_char_limit", SESSION_CHAR_LIMIT)
    out.setdefault("per_session", DEFAULT_PER_SESSION)
    return out


def _playthrough_id(net, agent=None, playthrough_id: str = "") -> str:
    if playthrough_id:
        return playthrough_id
    sess = scope(net, agent)
    if sess is not None:
        return str(sess.options.get("playthrough_id") or playthrough.DEFAULT_ID)
    return playthrough.DEFAULT_ID


def bind(net, session, agent):
    if session.options.get("task") == TASK:
        net.__dict__.setdefault("_playthrough_agents", {})[agent.id] = session


def scope(net, agent):
    return getattr(net, "_playthrough_agents", {}).get(agent.id) if agent is not None else None


def guard(net, agent, slug, name, args):
    if scope(net, agent) and name not in TOOLS:
        raise NetworkError(f"Playthrough agents script controller inputs: {name} isn't one of their tools.")


def left(net, slug: str, playthrough_id: str = playthrough.DEFAULT_ID) -> int:
    with net.progress.view():
        _project(net, slug)
    saved = playthrough.read(net, slug, playthrough_id)
    return 0 if (saved["complete"] or saved.get("dead_end")) else 1


def get(net, slug: str, agent=None, playthrough_id: str = "") -> str:
    """Return the saved playthrough script, verified milestones, notes, issues, and polished-global count."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent, playthrough_id)
    saved = playthrough.read(net, slug, pid)
    polished = playthrough.list_globals(net, slug, limit=200, polished_only=True)
    lines = [
        f"Playthrough: **{saved['name']}** (`{saved['id']}`)",
        f"Status: {'complete' if saved['complete'] else 'in progress'} "
        f"({len(saved['milestones'])} verified milestone(s), target: {saved['target']}"
        + (", starts from dev boot" if saved.get("dev_boot") else "")
        + ").",
        f"Polished RAM globals available: {len(polished)}"
        + ("" if polished else " (tip: run a Polish globals agent or inspect symbols with get_function/read_data)."),
    ]
    if saved.get("dev_boot"):
        from ..port import dev_boot as dev_boot_mod
        recipe = dev_boot_mod.read(net, slug).get("recipe")
        if recipe:
            lines.append(
                f"Dev boot active: boots straight into `{recipe['state']}` by VI {recipe['reach']['vi']} "
                "(both port and emulator runs automatically apply the dev boot recipe; no need to script title/menu skips)."
            )
        else:
            lines.append("Dev boot is enabled on this playthrough, but no dev boot recipe is currently recorded.")
    if saved["inputs"]:
        lines.append(f"\nCurrent verified controller script:\n```\n{saved['inputs']}\n```")
    else:
        lines.append("\nNo verified controller script saved yet.")
    if saved["milestones"]:
        lines.append("\nVerified milestones:")
        for m in saved["milestones"]:
            note = f" — {m['note']}" if m.get("note") else ""
            tag = " [FINAL]" if m.get("final") else ""
            lines.append(f"- VI {m['vi']}: **{m['name']}**{tag}{note}")
    if saved.get("notes"):
        by_kind: dict[str, list[str]] = {}
        for n in saved["notes"]:
            kind, text = playthrough.note_kind(n)
            by_kind.setdefault(kind, []).append(text)
        for kind, heading in (("goal", "NEXT GOAL"), ("blocked", "BLOCKED (don't retry without a new idea)"),
                              ("softlock", "Soft-locks"), ("mismatch", "Port vs emulator mismatches"),
                              ("input", "Inputs"), ("timing", "Timings"), ("state", "State variables"),
                              ("", "Saved findings")):
            if by_kind.get(kind):
                lines.append(f"\n{heading}:")
                lines.extend(f"- {t}" for t in by_kind[kind])
    if saved.get("issues"):
        lines.append("\nReported visual issues:")
        for iss in saved["issues"]:
            lines.append(f"- VI {iss.get('vi', 0)} [{iss.get('severity', 'medium')}]: **{iss.get('title', '')}** — {iss.get('description', '')}")
    return "\n".join(lines)


def _record_event(net, agent, slug: str, kind: str, detail: str) -> None:
    if agent is None:
        return
    try:
        with net.progress.view():
            proj = _project(net, slug)
        with net.project_store(proj["id"]).tx() as db:
            net._event(db, proj["id"], agent.id, kind, detail)
    except Exception:  # noqa: BLE001 - best-effort agent card metrics
        pass


def save_note(net, agent, slug: str, note: str, kind: str = "") -> str:
    """Save a concise playthrough finding so it survives context compaction and session restarts."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    saved = playthrough.add_note(net, slug, note, playthrough_id=pid, kind=kind)
    if saved["dead_end"]:
        return (
            f"Saved playthrough dead-end note ({len(saved['notes'])} total). "
            "This playthrough is now marked as a dead end and the agent will stop cleanly."
        )
    label = f" [{kind}]" if kind else ""
    return f"Saved playthrough note{label} ({len(saved['notes'])} total)."


def report_issue(
    net,
    agent,
    slug: str,
    title: str,
    description: str,
    vi: int,
    inputs: str = "",
    severity: str = "medium",
) -> str:
    """Record a potential rendering/visual bug observed in a playthrough screenshot."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    res = playthrough.add_visual_issue(net, slug, title, description, vi, inputs=inputs, severity=severity, playthrough_id=pid)
    iss = res["issue"]
    snap = f" (saved snapshot `{iss['snapshot']}`)" if iss.get("snapshot") else ""
    return f"Logged visual issue `{iss['title']}` at VI {iss['vi']} [{iss['severity']}]{snap} ({res['total']} total)."


def list_globals(net, slug: str, query: str = "", limit: int = 25, polished_only: bool = False) -> str:
    """List polished and named globals compactly (1 line per global) to conserve session context budget."""
    rows = playthrough.list_globals(net, slug, query=query, limit=limit, polished_only=polished_only)
    if not rows:
        return (
            f"No globals matched query `{query}`." if query
            else "No polished globals recorded yet (try polished_only=false or run a Polish globals agent)."
        )
    lines = []
    for r in rows:
        desc = r["description"] or "—"
        if len(desc) > 95:
            desc = desc[:92].rstrip() + "…"
        tag = " [SDK]" if r.get("sdk") else ""
        lines.append(f"- `{r['name']}` (0x{r['address']:08X}, `{r['c_type'] or r['width']}`){tag}: {desc}")
    return "\n".join(lines)


def _run_background(key: tuple, fn, wait_message: str):
    with _lock:
        job = _jobs.get(key)
        if job is None:
            job = _jobs[key] = {"result": None, "error": None, "done": threading.Event()}

            def work():
                try:
                    job["result"] = fn()
                except Exception as exc:  # noqa: BLE001 - surfaced to the calling MCP tool
                    job["error"] = exc
                finally:
                    job["done"].set()

            threading.Thread(target=work, daemon=True, name="playthrough-runner").start()
    if not job["done"].wait(WAIT):
        return None, wait_message
    with _lock:
        _jobs.pop(key, None)
    if job["error"] is not None:
        raise job["error"]
    return job["result"], None


def test_script(
    net,
    agent,
    slug: str,
    inputs: str,
    sample_vis: list[int],
    watch_globals: list[str] | None = None,
    target: str = "port",
    expansion_pak: bool = False,
    sample_range: str = "",
    *,
    run=None,
) -> str:
    """Run a controller script headless and return watched RAM global values across `sample_vis`."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    key = ("test", slug, pid, target, bool(expansion_pak), inputs, tuple(sample_vis or ()), tuple(watch_globals or ()), sample_range)
    res, waiting = _run_background(
        key,
        lambda: playthrough.test_script(
            net,
            slug,
            inputs,
            sample_vis,
            watch_globals,
            target=target,
            expansion_pak=expansion_pak,
            run=run,
            sample_range=sample_range,
            playthrough_id=pid,
        ),
        "Still running: the headless playthrough test is in progress. Call test_controller_script again with the same arguments shortly.",
    )
    if waiting:
        return waiting
    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1
    _record_event(net, agent, slug, "playthrough_run", str(max(res["vis"])) if res.get("vis") else "0")
    return res["text"]


def record_milestone(
    net,
    agent,
    slug: str,
    name: str,
    inputs: str,
    vi: int,
    checks,
    note: str = "",
    final: bool = False,
    target: str = "port",
    expansion_pak: bool = False,
    cross_check: bool = False,
    verify_repeat: int = 2,
    *,
    run=None,
    cross_run=None,
) -> str:
    """Verify a milestone's RAM assertions at `vi` and save the cumulative script if all checks pass."""
    with net.progress.view():
        _project(net, slug)
    if isinstance(checks, str):
        try:
            checks = json.loads(checks)
        except ValueError:
            raise NetworkError("`checks` must be a JSON array of {symbol, op, value, width?} objects.") from None
    pid = _playthrough_id(net, agent)
    key = (
        "milestone",
        slug,
        pid,
        name,
        target,
        bool(expansion_pak),
        inputs,
        vi,
        json.dumps(checks, sort_keys=True),
        bool(final),
        bool(cross_check),
        int(verify_repeat),
    )
    res, waiting = _run_background(
        key,
        lambda: playthrough.record_milestone(
            net,
            slug,
            name,
            inputs,
            vi,
            checks,
            note=note,
            final=final,
            target=target,
            expansion_pak=expansion_pak,
            playthrough_id=pid,
            run=run,
            cross_check=bool(cross_check),
            verify_repeat=int(verify_repeat),
            cross_run=cross_run,
        ),
        "Still verifying milestone: the headless run is in progress. Call record_playthrough_milestone again with the same arguments shortly.",
    )
    if waiting:
        return waiting
    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1
    fail_key = (getattr(agent, "id", None), slug, pid, " ".join(str(name).split()))
    if res.get("accepted"):
        _failures.pop(fail_key, None)
        _record_event(net, agent, slug, "playthrough_milestone", f"{vi}:{name}")
        return res["message"]
    _failures[fail_key] = _failures.get(fail_key, 0) + 1
    if _failures[fail_key] >= MAX_MILESTONE_FAILURES:
        return res["message"] + (
            f"\n\nThis is attempt {_failures[fail_key]} at `{name}`. Stop here: save_playthrough_note(kind='blocked') "
            "with what you tried and what you saw, set a different `goal`, and move on."
        )
    return res["message"]


def probe_input(
    net,
    agent,
    slug: str,
    inputs: str,
    button: str,
    at_vi: int,
    hold: int = 6,
    settle: int = 20,
    target: str = "port",
    expansion_pak: bool = False,
    *,
    run=None,
) -> str:
    """What RAM does pressing `button` at `at_vi` change? (two runs, compared, changed words named by symbol)"""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    key = ("probe", slug, pid, target, bool(expansion_pak), inputs, button, at_vi, hold, settle)
    res, waiting = _run_background(
        key,
        lambda: playthrough.probe_input(
            net, slug, inputs, button, at_vi, hold=hold, settle=settle, target=target,
            expansion_pak=expansion_pak, run=run, playthrough_id=pid,
        ),
        "Still running: the probe is in progress. Call probe_input_effect again with the same arguments shortly.",
    )
    if waiting:
        return waiting
    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 2
    _record_event(net, agent, slug, "playthrough_run", str(at_vi))
    return res["text"]


def capture_frames(
    net,
    agent,
    slug: str,
    inputs: str = "",
    count: int = 4,
    interval: float = 2.0,
    cols: int = 2,
    from_vi: int = 0,
    *,
    capture_fn=None,
) -> str:
    """Capture a contact sheet PNG of frames from the port running `inputs`, optionally starting after `from_vi`."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    key = ("frames", slug, pid, inputs, int(count), float(interval), int(cols), int(from_vi))
    res, waiting = _run_background(
        key,
        lambda: playthrough.capture_frames(
            net, slug, inputs=inputs, count=count, interval=interval, cols=cols, from_vi=from_vi,
            playthrough_id=pid, capture_fn=capture_fn,
        ),
        "Still capturing screenshots: the headless port run is in progress. Call capture_playthrough_frames again shortly.",
    )
    if waiting:
        return waiting
    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1
    _record_event(net, agent, slug, "playthrough_run", "0")
    return res["text"]


def prompt(net, session) -> str:
    from .agent_startup import project_facts
    with net.progress.view():
        title = project_facts(net, session.slug).get("title") or session.slug
        wish = net.instructions(session.slug)
    pid = str(session.options.get("playthrough_id") or playthrough.DEFAULT_ID)
    text = PROMPT.format(title=title, count=session.options.get("per_session", DEFAULT_PER_SESSION))
    saved = playthrough.read(net, session.slug, pid)
    if saved["inputs"] or saved["milestones"] or saved.get("notes") or saved.get("issues") or pid != playthrough.DEFAULT_ID:
        text += "\n\nCurrent saved playthrough state (from previous sessions):\n" + get(net, session.slug, playthrough_id=pid) + "\n"
    if wish:
        text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
    return text
