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
# The gamepad buttons a console button can be moved to (the standard layout SDL's gamepads and the browser's Gamepad API share:
# window/pads.h, web/pads.js); "DEFAULT" keeps the port's own layout.
PAD_SOURCES = ["SOUTH", "EAST", "WEST", "NORTH", "LSHOULDER", "RSHOULDER", "LTRIGGER", "RTRIGGER", "START", "LSTICK", "RSTICK"]
_EVERY = ["web", "ios", "window", "steamdeck", "retroid"]
PAD_NAMES = {"DEFAULT": "The port's own layout", "SOUTH": "Bottom face button (A on an Xbox pad)", "EAST": "Right face button (B)",
             "WEST": "Left face button (X)", "NORTH": "Top face button (Y)", "LSHOULDER": "Left shoulder", "RSHOULDER": "Right shoulder",
             "LTRIGGER": "Left trigger", "RTRIGGER": "Right trigger", "START": "Start", "LSTICK": "Left stick press",
             "RSTICK": "Right stick press"}
PAD_HINT = ("Which gamepad button presses this console button. The default layout is A on the bottom button, B on the other "
            "three face buttons, Z on either trigger, L and R on the shoulders. Pick one button to use it alone. A pad the "
            "system does not know needs a mapping line in a gamecontrollerdb.txt beside the settings file (native builds).")
# Each row: key, label, section, choices (`values`) or a `kind` of "text" / "image", default, hint, `applies` (the exports
# that carry it), `menu` False for a project-only row, `when` (another row the card needs on first). The choices are the settings menu's own words, uppercase, so the same text goes
# into options.ini and options.json and the menu rows (settings.h, web/settings.js) can read either unchanged.
SPEC = [
    {"key": "fps60", "label": "60 fps", "section": "Video", "values": ["OFF", "ON"], "default": "OFF",
     "hint": "Show the game at the screen's own refresh rate (60 a second and more) by drawing between the frames the "
             "game makes. The game's own timing and logic don't change: it still runs at the console's rate. In the "
             "browser's WebGL renderer the in-between pictures move each vertex between two consecutive frames; "
             "elsewhere two frames are blended, which can ghost fast motion a little.",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"]},
    {"key": "splash", "label": "Splash screen", "section": "Start", "values": ["ORIGINAL", "BEFORE", "INSTEAD"],
     "default": "ORIGINAL", "menu": False,
     "names": {"ORIGINAL": "Original (the game's own boot logos only)", "BEFORE": "Port splash, then the game's logos",
               "INSTEAD": "Port splash over the game's logos while it boots"},
     "hint": "A card of your own at the start: before the game begins, or over its boot logos while it boots (the game still "
             "runs underneath, so its logo sounds still play). Any key or button skips it. Nothing third-party is added: use "
             "plain text or your own image.",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"]},
    {"key": "splash_seconds", "label": "Splash length", "section": "Start", "values": ["2", "3", "5", "8"], "default": "3",
     "menu": False, "names": {"2": "2 seconds", "3": "3 seconds", "5": "5 seconds", "8": "8 seconds"},
     "hint": "How long the splash stays unless a player skips it.", "applies": ["web", "ios", "window", "steamdeck", "retroid"],
     "when": "splash"},
    {"key": "splash_text", "label": "Splash text", "section": "Start", "kind": "text", "max": 60, "default": "", "menu": False,
     "hint": "The words on a plain card. Empty: the game's title. Used when no image is chosen.",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"], "when": "splash"},
    {"key": "splash_image", "label": "Splash image", "section": "Start", "kind": "image", "default": "", "menu": False,
     "hint": "Your own picture, shown whole on a black 4:3 card. It is kept in this project's settings, so a release workflow "
             "makes the same export (and a project settings file in a public repository shows it).",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"], "when": "splash"},
    {"key": "scale", "label": "Internal resolution", "section": "Video", "values": ["1X", "2X", "3X", "4X"], "default": "2X",
     "hint": "How many times the console's resolution the WebGL renderer draws at (the picture is then scaled to the window). "
             "Higher is sharper and slower; 2X is the browser build's long-standing default. The software renderer draws "
             "as the console does, and the SDL window has no GPU renderer yet, so neither uses it.",
     "applies": ["web", "ios"]},
    {"key": "aspect", "label": "Aspect ratio", "section": "Video", "values": ["4:3", "16:9", "FILL"], "default": "4:3",
     "names": {"4:3": "4:3 (the console's, bars at the sides)", "16:9": "16:9 (the picture stretched to a wide shape)",
               "FILL": "Fill the window (stretched)"},
     "hint": "How the picture fills the screen. The game draws 4:3, so a wide choice stretches it: nothing more of the "
             "world is shown, which would need the game's own help.",
     "applies": ["web", "ios", "window", "steamdeck", "retroid"]},
    {"key": "texfilter", "label": "Texture filtering", "section": "Video", "values": ["GAME", "SHARP", "SMOOTH"], "default": "GAME",
     "names": {"GAME": "As the game asks (the console's)", "SHARP": "Sharp (nearest texel everywhere)",
               "SMOOTH": "Smooth (bilinear everywhere)"},
     "hint": "How textures are sampled in the WebGL renderer. \"As the game asks\" keeps the console's look; the other two "
             "override every textured draw. The software renderer and the SDL window always draw as the console does.",
     "applies": ["web", "ios"]},
    {"key": "vsync", "label": "Vertical sync", "section": "Video", "values": ["OFF", "ON"], "default": "OFF",
     "hint": "Wait for the display before showing each picture, which stops tearing. Browsers always sync to the display, so "
             "this is for the window builds.",
     "applies": ["window", "steamdeck", "retroid"]},
    {"key": "fullscreen", "label": "Start in full screen", "section": "Video", "values": ["OFF", "ON"], "default": "OFF",
     "hint": "Open the window full screen. A browser only goes full screen on a player's click, so the browser build can't "
             "start that way; its Full screen button is there.",
     "applies": ["window", "steamdeck", "retroid"]},
    {"key": "players", "label": "Controllers", "section": "Controls", "values": ["1", "2", "3", "4"], "default": "4",
     "names": {"1": "1 player", "2": "Up to 2 players", "3": "Up to 3 players", "4": "Up to 4 players"},
     "hint": "How many console controller ports are used. Each connected gamepad is one port, in the order they were plugged "
             "in (the first also answers to the keyboard and touch controls), instead of every pad being the first controller. "
             "A game that asks which controllers exist sees only as many as there are gamepads, up to this number.",
     "applies": _EVERY},
    {"key": "rumble", "label": "Rumble Pak", "section": "Controls", "values": ["OFF", "ON"], "default": "ON",
     "hint": "Plug a Rumble Pak into each connected controller, as far as the game checks for one (osMotorInit): the game's "
             "rumble then shakes that player's gamepad. With OFF the game finds none, as a console with no pak does.",
     "applies": _EVERY},
    {"key": "pad_a", "label": "Button A", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
    {"key": "pad_b", "label": "Button B", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
    {"key": "pad_z", "label": "Button Z", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
    {"key": "pad_l", "label": "Button L", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
    {"key": "pad_r", "label": "Button R", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
    {"key": "pad_start", "label": "Start", "section": "Controls", "values": ["DEFAULT"] + PAD_SOURCES, "default": "DEFAULT",
     "names": PAD_NAMES, "hint": PAD_HINT, "applies": _EVERY},
]
BY_KEY = {row["key"]: row for row in SPEC}


def defaults() -> dict:
    return {row["key"]: row["default"] for row in SPEC}


def menu_rows() -> list[dict]:
    """The rows a player's settings menu also has (a project-only row, like the splash, says `"menu": False`)."""
    return [row for row in SPEC if row.get("menu", True)]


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
        if row.get("kind") == "text":
            if not isinstance(choice, str):
                raise NetworkError(f"{row['label']}: write some words.")
            out[key] = " ".join(choice.split())[:row["max"]]
        elif row.get("kind") == "image":
            from . import splash
            out[key] = splash.check_image(choice)
        elif choice not in row["values"]:
            raise NetworkError(f"{row['label']}: choose one of {', '.join(row['values'])}.")
        else:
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
    """The page's `options.json`: every choice by key (uppercase words), so the page needn't know the defaults. The
    splash's words and picture travel as the picture itself (`splash.png`), not here."""
    record = normalize(options)
    return {"version": 1, **{k: v for k, v in record.items() if BY_KEY[k].get("kind", "choice") == "choice"}}


def for_window(options: dict | None) -> str:
    """The window builds' `options.ini`: the settings menu's file format, one `key=VALUE` line for every choice a menu row
    has (the splash travels in `splash.bin`, window/splash.h)."""
    record = normalize(options)
    return "".join(f"{row['key']}={record[row['key']]}\n" for row in menu_rows())


def splash_files(options: dict | None, title: str) -> dict:
    """What an export carries for the splash screen (splash.py): {} for "Original", else the picture for each build."""
    from . import splash
    return splash.export_files(normalize(options), title)


def card() -> list[dict]:
    """What the Porting card draws: the rows, with their choices and defaults."""
    return [dict(row) for row in SPEC]
