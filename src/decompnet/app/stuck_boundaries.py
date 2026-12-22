"""Put back the entries that a saved-progress sync deleted after a boundary decision made them (#7463, point 3).

A boundary decision that cuts a function (trim_start, split_end, split_gap, an adjust that shrinks it) keeps the head
row and creates the new entries beside it (boundary_repairs._commit); its Repair history record (`boundary-repair:`
settings) holds every row as it was before and after. Until #7463, syncing a save folder written before the decision
joined the pieces back (saves._join_saved_layout): it deleted the created rows and their symbols, put the head back at
its old extent and left its meta alone. In an N64 game a trim_start's head stayed archived as padding at its old
96 bytes, its new entry func_... was gone, and every action refused it ("archived"): nothing could claim the body, look
at its boundary again or trim it a second time. No event said what happened.

The invariant: a decision that is not undone and created entries still has those rows. A record is stuck when every
row it created is missing while its head is back at the extent it had before the decision (the join's mark; a
reimport or a later decision leaves something else, and is not ours to touch). The repair re-applies the record as it
saved it: the head goes back to its recorded after-state (for trim_start, the padding stub of the words before the
entry), the created rows come back under their own ids with their recorded bytes, assembly and carried C, their
symbols too, and attempts made on the archived head since the decision move to the trim's entry (the join moved
them there from it). The decision's time is refreshed in the head's meta, so an older save cannot join it again
(saves._decided_after), and the history's after-state follows, so Undo still works.

Re-applying is refused when anything could be newer work: the head is matched or claimed, its bytes or the original
image differ from the record, a created name, symbol or extent is taken by another live function. Then the head is
un-archived instead (an agent decides again) and the record is marked lost so it is never offered for undo or retried.
Each repaired function gets an event. Idempotent: a repaired record has its rows again, a lost one is undone. A
claimed head, a project in a room or an image that can't be read waits for the next time the project opens.

It runs by itself as project maintenance when a project is opened (project_activity.maintain), like lost_profiles.
ROM projects only: boundary decisions are ROM-only (boundary_repairs._supported) and a project-mode fork keeps its
layout in its own source files and git, which no save sync joins.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import time

from .boundary_repairs import FIELDS, PREFIX, _pack

log = logging.getLogger("decompnet")


def _bytes(saved):
    value = saved.get("target")
    return base64.b64decode(value["bytes"]) if isinstance(value, dict) and "bytes" in value else value


def _extent(saved) -> tuple:
    return saved.get("vram"), saved.get("rom_offset"), saved.get("size")


def _created_state(history, fid):
    return history["carried_after"] if str(fid) == str(history.get("carried_id")) else history["after"][str(fid)]


def _present(one, history, fid) -> bool:
    """Whether a created row is still there: its id, under its name or at its place (a real name may have replaced
    the name since; an id a deleted row had can be another function's now)."""
    state = _created_state(history, fid)
    return one("SELECT 1 FROM functions WHERE id=? AND (name=? OR (vram=? AND rom_offset=?))", int(fid),
               state.get("name"), state.get("vram"), state.get("rom_offset")) is not None


def _stuck(one, pid, history) -> bool:
    """Whether a record lost every row it created while its head went back to its old extent. `one(sql, *args)`."""
    if not isinstance(history, dict) or history.get("undone"):
        return False
    created, before = history.get("created") or [], history.get("before") or {}
    if not created or len(before) != 1 or any(_present(one, history, fid) for fid in created):
        return False
    (head_id, saved), = before.items()
    head = one("SELECT vram,rom_offset,size FROM functions WHERE id=? AND project_id=?", int(head_id), pid)
    return head is not None and _extent(dict(head)) == _extent(saved)


def candidates(net, proj) -> list[tuple[str, dict]]:
    """(settings key, history) of each decision whose created rows a sync deleted. Reads only."""
    if not net.is_rom(proj) or net.fork_slug(proj["slug"]):
        return []
    store = net.project_store(proj["id"])
    found = []
    for row in store.all("SELECT key,value FROM settings WHERE key LIKE ? ORDER BY key",
                         PREFIX + str(proj["id"]) + ":%"):
        try:
            history = json.loads(row["value"])
        except ValueError:
            continue
        if _stuck(store.one, proj["id"], history):
            found.append((row["key"], history))
    return found


def _refusal(db, net, proj, history) -> str | None:
    """Why re-applying the record could overwrite newer work (None: it is safe)."""
    pid = proj["id"]
    (head_id, before), = history["before"].items()
    head = db.execute("SELECT * FROM functions WHERE id=?", (int(head_id),)).fetchone()
    if head["status"] == "matched" or head["matched_source"]:
        return "it matches at its old extent now"
    if head["target"] != _bytes(before):
        return "its bytes differ from the recorded decision's"
    for fid in history["created"]:
        state = _created_state(history, fid)
        offset = state["rom_offset"] - before["rom_offset"]
        if _bytes(state) != _bytes(before)[offset:offset + state["size"]]:
            return f"the recorded {state['name']} is not part of it"
        if db.execute("SELECT 1 FROM functions WHERE project_id=? AND name=?", (pid, state["name"])).fetchone():
            return f"another function is called {state['name']} now"
        symbol = db.execute("SELECT address FROM symbols WHERE project_id=? AND name=?", (pid, state["name"])).fetchone()
        if symbol is not None and symbol["address"] != state["vram"]:
            return f"the symbol {state['name']} names another address now"
        lo, hi = state["rom_offset"], state["rom_offset"] + state["size"]
        if db.execute("SELECT 1 FROM functions WHERE project_id=? AND id<>? AND gone_mark IS NULL AND rom_offset<? "
                      "AND rom_offset+size>?", (pid, head["id"], hi, lo)).fetchone():
            return f"another function holds 0x{state['vram']:08X} now"
    return None


def _values(saved):
    return [base64.b64decode(saved[k]["bytes"]) if isinstance(saved[k], dict) and "bytes" in saved[k] else saved[k]
            for k in FIELDS]


def _reapply(db, net, proj, key, history) -> str:
    pid = proj["id"]
    (head_id, _), = history["before"].items()
    head_id = int(head_id)
    after = history["after"][str(head_id)]
    meta = json.loads(after.get("meta") or "{}")
    if isinstance(meta.get("boundary_decision"), dict):
        # (newer than any save written before now: an old layout must not join it a second time, saves._decided_after)
        meta["boundary_decision"]["restored"] = time.time()
    state = {**after, "meta": json.dumps(meta)}
    db.execute("UPDATE functions SET " + ",".join(k + "=?" for k in FIELDS) + " WHERE id=?",
               (*_values(state), head_id))
    for symbol in history.get("symbol_after") or []:
        if "address" in symbol:
            db.execute("UPDATE symbols SET address=?,size=? WHERE project_id=? AND name=?",
                       (symbol["address"], symbol["size"], pid, symbol["name"]))
    names = []
    ids = list(history["created"])
    for fid in list(ids):
        created = _created_state(history, fid)
        if db.execute("SELECT 1 FROM functions WHERE id=?", (int(fid),)).fetchone() is None:
            db.execute("INSERT INTO functions(id,project_id," + ",".join(FIELDS) + ") VALUES(?,?," +
                       ",".join("?" * len(FIELDS)) + ")", (int(fid), pid, *_values(created)))
        else:  # (its id is another function's now: a new one, and the record follows it so Undo still finds it)
            new = db.execute("INSERT INTO functions(project_id," + ",".join(FIELDS) + ") VALUES(?," +
                             ",".join("?" * len(FIELDS)) + ")", (pid, *_values(created))).lastrowid
            history["after"][str(new)] = history["after"].pop(str(fid))
            if str(history.get("carried_id")) == str(fid):
                history["carried_id"] = new
            ids[ids.index(fid)] = new
        names.append(created["name"])
        if created["name"] in (history.get("created_symbols") or []) and not db.execute(
                "SELECT 1 FROM symbols WHERE project_id=? AND name=?", (pid, created["name"])).fetchone():
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                       (pid, created["name"], created["vram"], created["size"], "func"))
    history["created"] = ids
    moved = 0
    entries = [fid for fid in ids
               if not json.loads(_created_state(history, fid).get("meta") or "{}").get("gone")]
    if history.get("action") == "trim_start" and entries:
        # The head was archived from the decision on, so what was tried on it since was tried on the entry: the join
        # moved those attempts onto the head when it deleted the entry.
        entry = int(entries[0])
        moved = db.execute("UPDATE attempts SET function_id=? WHERE function_id=? AND id>?",
                           (entry, head_id, history.get("attempt_id") or 0)).rowcount
    elif entries:
        # A cut that keeps the head's start: only attempts whose C defines the entry by name were the entry's.
        for fid in entries:
            name = _created_state(history, fid)["name"]
            for attempt in db.execute("SELECT id,source FROM attempts WHERE function_id=? AND id>?",
                                      (head_id, history.get("attempt_id") or 0)).fetchall():
                if re.search(r"\b" + re.escape(name) + r"\b", attempt["source"] or ""):
                    moved += db.execute("UPDATE attempts SET function_id=? WHERE id=?", (int(fid), attempt["id"])).rowcount
    if moved:
        db.execute("UPDATE functions SET attempts=MAX(0,attempts-?) WHERE id=?", (moved, head_id))
        for fid in entries:
            db.execute("UPDATE functions SET attempts=(SELECT COUNT(*) FROM attempts WHERE function_id=?) WHERE id=?",
                       (int(fid), int(fid)))
    # Undo compares the rows with the record's after-state: the refreshed decision time is part of it now.
    history["after"][str(head_id)] = _pack(db.execute("SELECT * FROM functions WHERE id=?", (head_id,)).fetchone())
    history.setdefault("repaired", []).append({"time": time.time(), "recreated": names, "attempts_moved": moved})
    db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(history), key))
    return (f"recreated {', '.join(names)} from its {history['action']} decision, which a saved-progress sync had "
            f"joined back ({moved} attempt(s) moved back to it)")


def _release(db, net, proj, key, history, reason) -> str:
    """Re-applying isn't safe: archived no longer, so an agent can look at the boundary again."""
    (head_id, _), = history["before"].items()
    head = db.execute("SELECT meta FROM functions WHERE id=?", (int(head_id),)).fetchone()
    meta = json.loads(head["meta"] or "{}")
    unarchived = bool(meta.pop("gone", None))
    meta.pop("boundary_classification", None)
    meta.pop("boundary_decision", None)
    meta["boundary_decision_lost"] = {"action": history.get("action"), "reason": reason, "time": time.time()}
    db.execute("UPDATE functions SET meta=? WHERE id=?", (json.dumps(meta), int(head_id)))
    history["undone"] = True
    history["lost"] = {"reason": reason, "time": time.time()}
    db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(history), key))
    return (f"its {history['action']} decision's entries were deleted by a saved-progress sync and can't be recreated "
            f"({reason}); " + ("un-archived it so its boundary can be decided again" if unarchived
                               else "left it open so its boundary can be decided again"))


def repair(net, slug: str, log_line=lambda line: None) -> dict:
    """Re-apply (or, where that isn't safe, release) every stuck boundary decision in a project."""
    from .boundary_repairs import _digest, _image, _invalidate
    check_cancel = getattr(log_line, "check_cancel", lambda: None)
    # (as stored: syncing saved progress first would queue behind its verification, and can need compilers)
    proj = net.project_row(slug, sync=False)
    found = candidates(net, proj)
    if not found:
        return {"repaired": [], "released": []}
    if slug in net.rooms or net._link(slug) is not None:
        # a room shares one layout, and boundary decisions wait until the project leaves it (boundary_repairs.apply)
        log_line(f"{len(found)} stuck boundary decision(s) wait until this project leaves its room")
        return {"repaired": [], "released": []}
    try:
        image = _digest(_image(net, proj)[0])
    except Exception as error:  # noqa: BLE001 - no image to compare with: nothing is changed blind, tried next time
        log_line(f"{len(found)} stuck boundary decision(s) wait for the original image ({error})")
        return {"repaired": [], "released": []}
    repaired, released, seen = [], [], set()
    store = net.project_store(proj["id"])
    while found:
        # (a later cut of the same head is stuck only once the earlier one is back: another round finds it)
        for key, _ in found:
            seen.add(key)
            check_cancel()
            line = _one(net, proj, store, key, image, log_line, repaired, released)
            if line:
                log.info("%s: %s", slug, line)
                log_line(line)
        found = [(key, history) for key, history in candidates(net, proj) if key not in seen]
    if repaired or released:
        _invalidate(net, proj)
    return {"repaired": repaired, "released": released}


def _one(net, proj, store, key, image, log_line, repaired, released) -> str | None:
    from .boundary_repairs import _invalidate_shared_entries
    with store.tx() as db:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        history = json.loads(row["value"]) if row else None
        # (checked again under the writer: a sync, an agent or Undo may have moved since)
        if history is None or not _stuck(lambda sql, *args: db.execute(sql, args).fetchone(), proj["id"], history):
            return None
        name = history["function"]
        (head_id, _), = history["before"].items()
        if db.execute("SELECT 1 FROM claims WHERE function_id=?", (int(head_id),)).fetchone():
            log_line(f"{name}: claimed; its stuck boundary decision is repaired once the claim ends")
            return None  # a claim ends: tried again the next time the project opens
        reason = "the original image changed" if image != history.get("image") else _refusal(db, net, proj, history)
        if reason is None:
            line = f"{name}: " + _reapply(db, net, proj, key, history)
            repaired.append(name)
        else:
            line = f"{name}: " + _release(db, net, proj, key, history, reason)
            released.append(name)
        _invalidate_shared_entries(db, proj["id"])
        net._event(db, proj["id"], None, "boundary", line[:1000])
    return line
