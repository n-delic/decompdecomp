"""An agent that finds a game's dev boot (docs/PORTING.md, "Dev boot"; port/dev_boot.py): the entry that starts
gameplay and the settings the menus would have written, so a port can start straight into the game.

It is a task like the port fixes (app/port_agents.py), with one unit of work instead of a queue: the game has a dev
boot or it doesn't. The agent reads the game's boot loop (get_function, get_callers), watches the real game in the
reversing emulator (watch_in_emulator: which code writes the game's mode variable, what a function is called with),
and records a recipe (record_dev_boot). A recipe is kept as the project's dev boot only when a headless run of the port
with it reaches the state its checks name and a run without it does not (port/dev_boot.judge). A recipe is data in
the project, never an edit of the game's C or its build setup, so agents here see no edit tools at all.

Reads happen inside `net.progress.view()`, as in the other task modules: a sync before each call takes seconds.
"""

from __future__ import annotations

import json
import threading

from ..network import NetworkError
from ..port import dev_boot

TASK = "boot"
TOOLS = frozenset({"project_info", "get_dev_boot", "record_dev_boot", "watch_in_emulator", "get_function", "get_callers",
                   "get_context", "read_data", "resolve_addresses", "search_code", "guess_struct", "guide"})
REQUIRED = frozenset({"project_info", "get_dev_boot", "record_dev_boot"})
PROMPT = (
    "You are a decompdecomp helper finding the dev boot of {title}, a game the user owns: a way for its PC port to "
    "start straight into {state} without the menus, for quick repeatable tests. The game's code is private: never "
    "publish it.\n"
    "What to find: (1) the game's mode or state variable, a word of RAM that holds gameplay while a level is "
    "running and something else in the menus: watch_in_emulator(kind=\"write\") on a candidate, with a controller "
    "script that plays through the menus (guide(\"dev-boot\") says how), shows which code writes it and when. "
    "(2) The entry that builds that state: the function the menus' last step calls (get_callers walks up from it). "
    "(3) The settings the menus would have written first (the chosen level, the player count, a difficulty): the "
    "words that differ in RAM between a game started the usual way and the boot you intend, which you read the "
    "same way. Then record_dev_boot(recipe): the recipe is accepted only when the port, started with it, has the "
    "checks' words at their gameplay values at the retrace you name and still 120 retraces later, and the port "
    "started without it doesn't. A refusal says which word was wrong; adjust and record again.\n"
    "Never edit the game's C or its build setup: the recipe is data (addresses and values). Read guide(\"dev-boot\") "
    "once. If get_dev_boot says a dev boot is recorded already, end the session unless the user's instructions ask "
    "for another state. Work through at most {count} recipes this session, then end; if after several tries "
    "nothing is accepted, end with a note of what you found (add_note is not available: say it in your last message)."
)


def _project(net, slug):
    proj = net.project_row(slug)
    if not net.is_rom(proj):
        raise NetworkError("A dev boot is found for projects decompdecomp split from a ROM (ROADMAP.md, Ports).")
    if net.console(proj).port_kit is None:
        raise NetworkError("This console has no port kit yet, so there is no port to start in a state (ROADMAP.md, Ports).")
    return proj


def configure(net, slug, options, count):
    """A boot task needs a ROM project whose console has a port, and no accepted recipe yet."""
    if options.get("task") != TASK:
        return options
    with net.progress.view():
        _project(net, slug)
    if dev_boot.read(net, slug)["recipe"]:
        raise ValueError("This game has a dev boot already (Porting → Dev boot). Forget it first to find another.")
    return options


def bind(net, session, agent):
    if session.options.get("task") == TASK:
        net.__dict__.setdefault("_boot_agents", {})[agent.id] = session


def scope(net, agent):
    return getattr(net, "_boot_agents", {}).get(agent.id) if agent is not None else None


def guard(net, agent, slug, name, args):
    """Keep dev boot agents to their tools."""
    if scope(net, agent) and name not in TOOLS:
        raise NetworkError(f"Dev boot agents find the way a port starts in a state: {name} isn't one of their tools.")


def left(net, slug) -> int:
    with net.progress.view():
        _project(net, slug)
    return 0 if dev_boot.read(net, slug)["recipe"] else 1


def get(net, slug) -> str:
    """What is recorded: the accepted recipe, and the last tries with why each was refused."""
    with net.progress.view():
        _project(net, slug)
    saved = dev_boot.read(net, slug)
    lines = [dev_boot.summary(saved)]
    if saved["recipe"]:
        lines.append("```json\n" + _json(saved["recipe"]) + "\n```")
    for n, t in enumerate(saved["tries"], 1):
        v = t["verdict"]
        lines.append(f"Try {n} (newest first): {v['status']}"
                     + (f", {v['reason']}" if v.get("reason") else "") + "\n```json\n" + _json(t["recipe"]) + "\n```")
    lines.append("The recipe's format: guide(\"dev-boot\").")
    return "\n".join(lines)


def _json(value) -> str:
    return json.dumps(value, indent=1)


WAIT = 90  # seconds a call waits for the judge: building and running the port twice takes longer than a tool's deadline
_judging: dict[tuple, dict] = {}
_lock = threading.Lock()


def record(net, agent, slug, recipe, log=print, *, run=None) -> str:
    """Judge and keep an agent's recipe: a headless run of the port with it, and one without. The runs go on in the
    background; a call that outlasts WAIT answers "still judging", and the same call again finds the result."""
    with net.progress.view():
        _project(net, slug)
    if isinstance(recipe, str):
        try:
            recipe = json.loads(recipe)
        except ValueError:
            raise NetworkError("The recipe isn't JSON: give an object {state, redirect, writes, reach, note}.") from None
    key = (slug, json.dumps(dev_boot.parse(recipe), sort_keys=True))
    with _lock:
        job = _judging.get(key)
        if job is None:
            job = _judging[key] = {"text": None, "error": None, "done": threading.Event()}

            def work():
                try:
                    job["text"] = dev_boot.record(net, slug, recipe, log, run=run)
                except Exception as e:  # (handed to the call that asked: ForkError and NetworkError say what to do)
                    job["error"] = e
                finally:
                    job["done"].set()
            threading.Thread(target=work, daemon=True, name="dev-boot-judge").start()
    if not job["done"].wait(WAIT):
        return ("Still judging: the port is being built and run with the recipe, and again without it. Call "
                "record_dev_boot again with the same recipe in a minute.")
    with _lock:
        _judging.pop(key, None)
    if job["error"] is not None:
        raise job["error"]
    return job["text"]


def prompt(net, session) -> str:
    from .agent_startup import project_facts
    title = project_facts(net, session.slug).get("title") or session.slug
    text = PROMPT.format(title=title, state=session.options.get("state") or "gameplay",
                         count=session.options.get("per_session", 3))
    if wish := net.instructions(session.slug):
        text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
    return text
