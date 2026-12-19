"""Values a project's work bumps all the time, kept beside its settings rather than in them.

A project's settings (`projects.config`) are one JSON text that every compile, brief and page parses, shared by
version (project.settings). The usage spend (every agent's usage report) and the saved-progress revision (every save)
were in it: on a busy home a dozen projects rewrote megabytes of settings every 20 seconds, so every process parsed
them again, and parsing settings was a fifth of the app's CPU. They live in the project database's `settings` table
now, one row per project; a value still in the settings from before is the starting point."""
import json

SPEND = "spend"
REVISION = "progress_revision"


def _key(name: str, project_id: int) -> str:
    return f"project-{name}:{project_id}"


def stored(net, proj, name: str):
    """The value kept here; None before the first update."""
    row = net.project_store(proj["id"]).one("SELECT value FROM settings WHERE key=?", _key(name, proj["id"]))
    return json.loads(row["value"]) if row is not None else None


def read(net, proj, name: str):
    """The value, or the one the project's settings held before it moved here (None: neither)."""
    value = stored(net, proj, name)
    return value if value is not None else net.cfg(proj).get(name)


def update(net, proj, name: str, change):
    """Write change(current value) in one transaction (current: as read() gives it) and return it; change may return
    the value it was given to write nothing."""
    store = net.project_store(proj["id"])
    key = _key(name, proj["id"])
    with store.tx() as db:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is not None:
            current = json.loads(row["value"])
        else:
            config = db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()
            current = json.loads(config["config"]).get(name) if config and config["config"] else None
        value = change(current)
        if value != current or row is None:
            db.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, json.dumps(value)))
    return value
