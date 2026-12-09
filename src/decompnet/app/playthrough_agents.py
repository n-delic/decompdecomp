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
    "resolve_addresses", "watch_in_emulator", "guide",
})
REQUIRED = frozenset({
    "project_info", "get_playthrough", "list_polished_globals",
    "test_controller_script", "record_playthrough_milestone",
})
PROMPT = (
    "You are a decompdecomp helper scripting controller inputs to play through {title}, a game the user owns. "
    "The game's code is private: never publish it.\n"
    "Workflow:\n"
    "1. Call get_playthrough() to see the current saved controller script and verified milestones so far.\n"
    "2. Call list_polished_globals(query='menu state title level player') with space-separated keywords (OR search) "
    "to find the key RAM variables in 1-2 calls (avoid spamming many separate searches, which burns context budget). "
    "Read callers with get_function only when you need exact button/enum constants.\n"
    "3. Iteratively extend the controller script using NUMERIC VI timestamps in ascending order, e.g. "
    "`\"120:START,150:,240:A+SX=60,270:\"` (never write literal `vi:` — the number before `:` is the VI when those "
    "buttons start being held, and an empty right-hand side like `150:` releases all buttons; valid buttons: A B Z "
    "START L R UP DOWN LEFT RIGHT CU CD CL CR, stick: SX=n SY=n where n is -80..80). Call "
    "test_controller_script(inputs, sample_vis, watch_globals, target='port') to run headless and observe exact RAM "
    "values at each sampled VI. Call capture_playthrough_frames(inputs, count=4, interval=3.0, cols=2, from_vi=...) "
    "to capture an inline contact sheet PNG (pass `from_vi` to skip early logos and inspect later scenes directly). "
    "If you spot a potential rendering/visual bug in a screenshot (missing textures, garbled UI, wrong colors, black "
    "screen, stretched geometry), log it with report_visual_issue(title, description, vi, severity=...) for later port debugging.\n"
    "4. Once your script reliably reaches a meaningful checkpoint (past title screen, file select, level start, "
    "objective/boss, next level, or game completion), call record_playthrough_milestone(name, inputs, vi, checks, "
    "note=..., final=...) with concrete RAM assertions (`[{{\"symbol\": \"gLevelId\", \"op\": \"==\", \"value\": 1}}]`). "
    "Only milestones whose RAM checks pass are saved. Use save_playthrough_note(note) to record key facts you learn "
    "(e.g. button bit masks, menu timing, level IDs) so they survive context compaction.\n"
    "Never edit the game's C or build files. Build on the previously saved script so every milestone stays verified. "
    "Work through up to {count} milestones this session, then end; the app continues in the next session. Set "
    "`final=true` only when the full playthrough goal is reached."
)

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
    if new_name or out.get("playthrough_id") == "__new__":
        if not new_name:
            existing = playthrough.list_playthroughs(net, slug)
            new_name = f"Playthrough {len(existing) + 1}"
        created = playthrough.create(net, slug, new_name, base_id=base_id)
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
    return 0 if playthrough.read(net, slug, playthrough_id)["complete"] else 1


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
        f"({len(saved['milestones'])} verified milestone(s), target: {saved['target']}).",
        f"Polished RAM globals available: {len(polished)}"
        + ("" if polished else " (tip: run a Polish globals agent or inspect symbols with get_function/read_data)."),
    ]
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
        lines.append("\nSaved findings:")
        for n in saved["notes"]:
            lines.append(f"- {n}")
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


def save_note(net, agent, slug: str, note: str) -> str:
    """Save a concise playthrough finding so it survives context compaction and session restarts."""
    with net.progress.view():
        _project(net, slug)
    pid = _playthrough_id(net, agent)
    saved = playthrough.add_note(net, slug, note, playthrough_id=pid)
    return f"Saved playthrough note ({len(saved['notes'])} total)."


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
    *,
    run=None,
) -> str:
    """Run a controller script headless and return watched RAM global values across `sample_vis`."""
    with net.progress.view():
        _project(net, slug)
    key = ("test", slug, target, bool(expansion_pak), inputs, tuple(sample_vis or ()), tuple(watch_globals or ()))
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
    *,
    run=None,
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
        ),
        "Still verifying milestone: the headless run is in progress. Call record_playthrough_milestone again with the same arguments shortly.",
    )
    if waiting:
        return waiting
    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1
    if res.get("accepted"):
        _record_event(net, agent, slug, "playthrough_milestone", f"{vi}:{name}")
    return res["message"]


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
