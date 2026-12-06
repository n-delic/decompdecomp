"""Writes the MCP gateway makes itself (gateway/src/writes.rs): which helpers it may serve them for, and what the app
does for each one it reports.

The gateway answers `add_note` and `upvote_repair_example` from the project's own database, in one transaction behind
this app's writer admission (writer_gate.py), with the rows and the reply the app's handlers give (tests/test_gateway_writes.py
compares them). Both tools change only rows in that database and nothing the app keeps in memory:
- `add_note`: a `notes` row (or the helper's session note, appended to) and a `note` event. The progress_dirty
  triggers mark the project for the autosave, which publishes the saved folder, as for a note this process wrote.
  Nothing reads notes from a cache. The one thing the app's call also did, telling a recheck that is running that a
  foreground call changed the project (`Progress.foreground_changed`, in tools._tool_foreground), is `applied` here.
- `upvote_repair_example`: a `repair_example_votes` row. Nothing but its readers' SQL counts votes.
- `report_candidate_issue`: one `candidate-quality:<id>` setting and the `investigation` event the dispatcher
  (`session_followups.investigation_completed`) adds afterwards; both are written in the gateway's transaction.
  Nothing is kept in memory (`candidate_quality.records` reads the setting each time).
- `release_function`, only when the helper holds no claim on the function (a retry of a release that went through,
  or a claim that lapsed): the answer the app's receipts repeat, or "already released", with the findings noted, and
  the receipts the app writes for it. Releasing a held function is the app's (below).
Not here, and why: the tools that change what the app keeps or does more than a row (release_function of a held
function: its claim row, the session's budget, push-back rules, stall and quality records, and the repair job it
queues, whose id is in the reply; share_knowledge's agreement and room sharing,
suggest, edit_context and rename_symbol, which publish files and drop caches, report_repair, report_data_region) stay with the app.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("decompdecomp")

# (gateway/src/writes.rs TOOLS)
WRITE_TOOLS = ("add_note", "upvote_repair_example", "report_candidate_issue", "release_function")


def writers(net, helpers: dict) -> list[int]:
    """The helpers whose plain writes the gateway may answer: those whose calls the app would run with nothing more
    than the handler. Anything the app wraps a call in for them is its to do: a focused run, an automatic assignment,
    an asset, boundary, data or port assignment, a session budget about to rotate the conversation."""
    from ..network import Agent
    from . import (
        asset_agents,
        automatic_assignment,
        boundary_investigations,
        data_agents,
        focused_agents,
        port_agents,
        session_budget,
    )
    out = []
    for agent_id, slug in helpers.items():
        try:
            agent = Agent(int(agent_id), "", "", False)
            if (asset_agents.scope(net, agent) or boundary_investigations.scope(net, agent) or data_agents.scope(net, agent)
                    or port_agents.scope(net, agent) or focused_agents.scope(net, agent)
                    or automatic_assignment.enabled(net, agent)):
                continue
            budget = session_budget.current(net, agent, slug)
            if budget is not None and (budget.rotate or budget.waiting):
                continue
            out.append(int(agent_id))
        except Exception:  # (anything unexpected: the app answers this helper)
            continue
    return sorted(out)


def applied(net, slug: str, name: str, write) -> None:
    """What the app does for a write the gateway made and reported (tool_reader.apply_report), beyond the
    transcript, session budget and usage every reported call gets."""
    if not isinstance(write, dict):
        return
    if (name == "add_note" and write.get("kind") == "note") or (name == "release_function" and write.get("kind") == "release"):
        progress = getattr(net, "progress", None)
        # tools._tool_foreground: a note (and a release, which notes) is a foreground change a running recheck must read again. Reading the
        # recheck needs no lock; setting it takes the project's, which a long save may hold: that waits off the
        # thread that reads the gateway's reports.
        if progress is not None and slug in getattr(progress, "rechecking", {}):
            threading.Thread(target=progress.foreground_changed, args=(slug, str(write.get("function") or "")),
                             daemon=True, name="gateway-write-applied").start()
