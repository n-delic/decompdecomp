"""decompdecomp: an app where AI agents decompile games you own into C that builds them again, byte for byte."""

import os
import sys

__version__ = "1.0.14-rr.1"

# A thread that gives up the GIL (every sqlite row step does) waits for it up to one switch interval for each busy
# Python thread ahead of it. At the default 5 ms, with a few compute threads running, a 1,700-row read took 18 s of
# wall time for 0.04 s of CPU, a three-statement claim write held the project's single writer for 38 s, and every
# lane and worker queued behind it (measured: 0.18 s at 0.5 ms). Every process of the app imports this package.
# DECOMP_SWITCH_INTERVAL (seconds) overrides it; 0 keeps Python's default.
try:
    _interval = float(os.environ.get("DECOMP_SWITCH_INTERVAL", "0.0005"))
except ValueError:
    _interval = 0.0005
if _interval > 0:
    sys.setswitchinterval(_interval)


def _hide_console_windows() -> None:
    """Windows: every console program a GUI process starts (a compiler, objdiff, git, the judge's workers) opens its
    own console window unless told not to. Verifying a project's saved functions compiles hundreds of them, and a
    user saw about a hundred windows a minute pile up. Over a hundred places start programs, so new ones would keep
    forgetting CREATE_NO_WINDOW: make it the default for every Popen that asks for no window flags of its own
    (CREATE_NEW_CONSOLE, used for sign-in terminals, is left alone). DECOMP_SHOW_CONSOLES=1 turns it off."""
    if sys.platform != "win32" or os.environ.get("DECOMP_SHOW_CONSOLES") == "1":
        return
    import subprocess
    if getattr(subprocess.Popen, "_decomp_hidden", False):
        return
    original = subprocess.Popen.__init__
    window_flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

    def __init__(self, *args, creationflags=0, **kwargs):
        if not creationflags & window_flags:
            creationflags |= subprocess.CREATE_NO_WINDOW
        original(self, *args, creationflags=creationflags, **kwargs)

    subprocess.Popen.__init__ = __init__
    subprocess.Popen._decomp_hidden = True


_hide_console_windows()


def utf8_output() -> None:
    """Windows: output into a pipe or file is written in the ANSI code page there, where printing a "→" or a user name
    with letters outside it crashes. Write UTF-8 instead (a console window shows everything anyway)."""
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
