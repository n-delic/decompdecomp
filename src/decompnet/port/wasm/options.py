"""Optional features of an N64 port, chosen once per project in the Porting tab's "Port options" card and carried by
every export (docs/PORTING.md, "Port options").

One list, `SPEC`, says what exists: its key, label, choices, default and a sentence for the card. The card is drawn from
it (`GET /api/port-options`), the choice is kept in the project's database like the touch layout, and each export
carries it to the player:
- the browser build (and the iPhone/iPad project, which holds the same page) gets `options.json` (`for_web`);
- the window builds (the Mac app, the Steam Deck's and Retroid's folders) get `options.ini` (`for_window`), the same
  `KEY=VALUE` lines the in-game settings menu keeps (consoles/n64/port_wasm/window/settings.h), read before the
  player's own `settings.ini`: the project's choice is the default, the player's change wins.
A player changes any of them in the port's settings menu; nothing here touches what the game computes, so Check
pictures, Check state and the lockstep runs never read it (tests/test_port_options.py).
"""

from __future__ import annotations

import json

from ...network import NetworkError

KEY = "port-options:{}"
# (key, label, choices, default, hint). The choices are the settings menu's own words, uppercase, so the same text goes
# into options.ini and options.json and the menu rows (settings.h, web/settings.js) can read either unchanged.
SPEC = [
    {"key": "fps60", "label": "60 fps", "section": "Video", "values": ["OFF", "ON"], "default": "OFF",
     "hint": "Show the game at the screen's own refresh rate (60 a second and more) by drawing between the frames the "
             "game makes. The game's own timing and logic don't change: it still runs at the console's rate. In the "
             "browser's WebGL renderer the in-between pictures move each vertex between two consecutive frames; "
             "elsewhere two frames are blended, which can ghost fast motion a little.",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"]},
]
BY_KEY = {row["key"]: row for row in SPEC}


def defaults() -> dict:
    return {row["key"]: row["default"] for row in SPEC}


def normalize(value) -> dict:
    """The record checked: a choice that is not one of its row's values is an error (the card only sends valid ones);
    keys it doesn't know are dropped, and what's missing takes its default."""
    out = defaults()
    if value is None:
        return out
    if not isinstance(value, dict):
        raise NetworkError("Port options are a set of choices from the Porting tab's Port options card.")
    for key, choice in value.items():
        row = BY_KEY.get(key)
        if row is None:
            continue
        if choice not in row["values"]:
            raise NetworkError(f"{row['label']}: choose one of {', '.join(row['values'])}.")
        out[key] = choice
    return out


def read_saved(net, slug: str) -> dict | None:
    """What the user saved for the project, or None if they never opened the card."""
    project = net.project_row(slug, sync=False)
    row = net.project_store(project["id"]).one("SELECT value FROM settings WHERE key=?", KEY.format(project["id"]))
    if not row:
        return None
    try:
        return normalize(json.loads(row["value"]))
    except (ValueError, NetworkError):
        return None


def read(net, slug: str) -> dict:
    return read_saved(net, slug) or defaults()


def save(net, slug: str, value) -> dict:
    clean = normalize(value)
    project = net.project_row(slug, sync=False)
    with net.project_store(project["id"]).tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (KEY.format(project["id"]), json.dumps(clean)))
    return clean


def for_web(options: dict | None) -> dict:
    """The page's `options.json`: every choice by key (uppercase words), so the page needn't know the defaults."""
    return {"version": 1, **normalize(options)}


def for_window(options: dict | None) -> str:
    """The window builds' `options.ini`: the settings menu's file format, one `key=VALUE` line for every choice."""
    return "".join(f"{key}={choice}\n" for key, choice in normalize(options).items())


def card() -> list[dict]:
    """What the Porting card draws: the rows, with their choices and defaults."""
    return [dict(row) for row in SPEC]
