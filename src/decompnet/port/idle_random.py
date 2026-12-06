"""The game's libultra `guRandom`, for the port's one draw per retrace (docs/PORTING.md, "Runs repeat").

On the console an idle thread calls `guRandom` whenever the CPU idles, so the generator moves with timing; a port
draws one number per retrace in its place (the thread glue, port_glue/threads.c, and the WebAssembly host, host.c),
which needs to know which function the game's `guRandom` is. A project that polished the name has it; a game whose
function still carries an automatic name is found the way every library function is: a full-size signature match
(app/sdk_identity.py, the SDK signature tables) or a person's confirmation for the port (identities.py), never a
familiar name or a hash of relocated bytes. A function whose signature names several library routines is not taken.

The registration the native port needs is a small C file in the project's `port/src` (`REGISTER`): it holds only the
function's name, and a constructor hands it to the glue before `main`.
"""

from __future__ import annotations

NAME = "guRandom"
REGISTER = "port_idle_random.c"


def find(net, proj) -> str | None:
    """The name of the project's function that is libultra's guRandom, or None: the project's own name for it, else
    the function library detection (or the user's confirmation) says it is, when that says nothing else."""
    from ..app.sdk_identity import identify
    from .identities import confirmed

    rows = net.project_store(proj["id"]).all("SELECT id, name FROM functions WHERE project_id=?", proj["id"])
    for r in rows:
        if r["name"] == NAME:
            return r["name"]
    found = identify(net, proj, net.sdk_functions(proj), include_asm=True, builtin=True) | confirmed(net, proj)
    named = sorted(r["name"] for r in rows if (found.get(r["id"]) or {}).get("names") == [NAME])
    return named[0] if len(named) == 1 else None


def source(name: str) -> str:
    """The registration file for the native port: the glue's `port_idle_random_function` given the game's function
    before main (a game without one has no such file, and the glue draws nothing)."""
    return ("/* Hands the game's guRandom to the thread glue (port/idle_random.py); no game data. */\n"
            "#include <stdint.h>\n"
            "void port_idle_random_function(uint32_t (*fn)(void));\n"
            f"uint32_t {name}(void);\n"
            "__attribute__((constructor)) static void port_register_idle_random(void) "
            f"{{ port_idle_random_function({name}); }}\n")
