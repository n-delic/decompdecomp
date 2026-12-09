"""Name string globals after their text, as Ghidra does: `D_8006235C` holding "Hello, world\\n" becomes
`s_Hello_world_8006235C`. The address stays in the name, so every name is unique and the symbol is still found by
where it is. Done once at import and reimport for ROM projects, through the engine's batch rename, so headers,
matched sources and attempts change together (and only if every affected match still matches)."""

from __future__ import annotations

import logging
import re

from ..network import NetworkError

log = logging.getLogger(__name__)

PREFIX = "s_"
MAX_TEXT = 24  # characters of the string kept in the name
MIN_ALNUM = 2  # a string with less text than this (one letter, only punctuation) says nothing
_GENERATED = re.compile(r"^D_([0-9A-F]{8})$")
_ESCAPE = re.compile(r'\\(?:[0-7]{1,3}|x[0-9a-fA-F]{2}|.)')
_SIMPLE = {"n": " ", "t": " ", "r": " ", "0": ""}


def _decode(preview: str) -> str:
    """The text of an assembler string operand (`"Hello\\n"`, spimdisasm's octal escapes), as ASCII where it is."""
    text = preview.strip()
    if text.startswith('"'):
        text = text[1:]
    if text.endswith('"') and not text.endswith('\\"'):
        text = text[:-1]

    def one(match: re.Match) -> str:
        esc = match[0][1:]
        if esc in _SIMPLE:
            return _SIMPLE[esc]
        if esc[0] in "01234567" or esc[0] == "x":
            code = int(esc[1:] if esc[0] == "x" else esc, 16 if esc[0] == "x" else 8)
            return chr(code) if 0x20 <= code < 0x7F else " "
        return esc  # \" \\ ...

    return _ESCAPE.sub(one, text)


def string_name(preview: str, address: int) -> str | None:
    """`s_Some_text_8006235C` for a string symbol, or None when its text can't make a useful name."""
    text = _decode(preview)
    words = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    if sum(c.isalnum() for c in words) < MIN_ALNUM:
        return None
    if len(words) > MAX_TEXT:
        cut = words[:MAX_TEXT]
        if words[MAX_TEXT] != "_" and "_" in cut:  # end on a whole word where there is one
            cut = cut.rsplit("_", 1)[0]
        words = cut.strip("_")
    return f"{PREFIX}{words}_{address:08X}"


def name_strings(net, slug: str, log_fn=print) -> int:
    """Rename a ROM project's unnamed string globals after their text. Returns how many were renamed."""
    if net.fork_slug(slug):
        return 0
    proj = net._project(slug)
    if not net.is_rom(proj) or net._link(slug):  # (a room's guest: the host names them)
        return 0
    store = net.project_store(proj["id"])
    rows = store.all("SELECT name, address, preview FROM symbols WHERE project_id=? AND kind='string' "
                     "AND preview IS NOT NULL AND preview<>'' ORDER BY address", proj["id"])
    taken = {r["name"] for r in store.all("SELECT name FROM symbols WHERE project_id=?", proj["id"])}
    taken |= {r["name"] for r in store.all("SELECT name FROM functions WHERE project_id=?", proj["id"])}
    pairs: list[tuple[str, str]] = []
    for r in rows:
        match = _GENERATED.match(r["name"])
        if not match or int(match[1], 16) != r["address"]:
            continue
        new = string_name(r["preview"], r["address"])
        if new is None or new in taken:
            continue
        taken.add(new)
        pairs.append((r["name"], new))
    if not pairs:
        return 0
    try:
        agent, _ = net.local_agent("strings")
        said = net.rename_symbols(agent, slug, pairs, f"name {len(pairs)} string globals after their text")
    except NetworkError as e:
        said = str(e)
    except Exception:  # noqa: BLE001 - naming is a convenience: it must never fail an import
        log.warning("string naming failed on %s", slug, exc_info=True)
        return 0
    if said.startswith("✅"):
        log_fn(f"named {len(pairs)} string globals after their text (s_Hello_world_80001234)")
        return len(pairs)
    log_fn(f"string globals keep their D_ names: {said}")
    return 0
