"""RAM-guided controller scripting for a game's port or reference emulator.

Agents iteratively build a controller input script (`vi:BUTTONS,...`) by running the built port (or the console's
reference emulator) headless, sampling the game's polished RAM globals at chosen retraces (VIs), and verifying each
milestone (past title screen, entered level 1, defeated boss, reached ending) against concrete RAM assertions.

Verified scripts and milestones are saved in `<project_root>/build/playthrough/script.json` so they can be reused in
Screenshot sheet, Check behaviour, Scan for rendering faults, or continued in later agent sessions.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import re
import shutil
import struct
import tempfile
import time
from pathlib import Path

from ..app import globals_view
from ..network import NetworkError

MAX_VI = 36_000  # 10 minutes at 60 VIs/sec
MAX_SAMPLES = 16
MAX_WATCH = 32
MAX_INPUT_CHARS = 50_000
VALID_OPS = frozenset({"==", "!=", ">", ">=", "<", "<="})
VALID_BUTTONS = frozenset({
    "A", "B", "Z", "START", "L", "R",
    "UP", "DOWN", "LEFT", "RIGHT",
    "CU", "CD", "CL", "CR",
})
_STICK_RE = re.compile(r"^S[XY]=(-?\d+)$")
VALID_WIDTHS = {
    1: ("b", 1),
    2: ("h", 2),
    4: ("i", 4),
    "s8": ("b", 1),
    "u8": ("B", 1),
    "s16": ("h", 2),
    "u16": ("H", 2),
    "s32": ("i", 4),
    "u32": ("I", 4),
    "f32": ("f", 4),
}


DEFAULT_ID = "default"
DEFAULT_NAME = "Main playthrough"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def folder(root: Path) -> Path:
    return Path(root) / "build" / "playthrough"


def runs_folder(root: Path) -> Path:
    return folder(root) / "runs"


_IMAGE_NAME_RE = re.compile(r"^[a-z0-9_-]+\.png$")


def image_path(root: Path, filename: str) -> Path | None:
    """Resolve a saved playthrough screenshot/snapshot filename safely inside `build/playthrough/`."""
    name = str(filename or "").strip()
    if not _IMAGE_NAME_RE.fullmatch(name):
        return None
    path = folder(root) / name
    return path if path.is_file() else None


def _clean_id(playthrough_id: str | None) -> str:
    pid = str(playthrough_id or "").strip().lower()
    if not pid or pid == DEFAULT_ID:
        return DEFAULT_ID
    if not _ID_RE.match(pid):
        raise NetworkError(f"Invalid playthrough id `{playthrough_id}`.")
    return pid


def script_file(root: Path, playthrough_id: str = DEFAULT_ID) -> Path:
    pid = _clean_id(playthrough_id)
    if pid == DEFAULT_ID:
        return folder(root) / "script.json"
    return runs_folder(root) / f"{pid}.json"


def _slugify_id(name: str, existing: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "playthrough"
    if base == DEFAULT_ID:
        base = "playthrough"
    candidate = base
    n = 2
    while candidate in existing:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def _clean_clock(clock: str | None) -> str:
    val = str(clock or "vi").strip().lower()
    return val if val in ("vi", "frames", "swaps") else "vi"


def _empty_state(playthrough_id: str = DEFAULT_ID, name: str | None = None) -> dict:
    pid = _clean_id(playthrough_id)
    return {
        "id": pid,
        "name": name or (DEFAULT_NAME if pid == DEFAULT_ID else pid),
        "inputs": "",
        "target": "port",
        "clock": "vi",
        "vtime": False,
        "dev_boot": False,
        "milestones": [],
        "notes": [],
        "issues": [],
        "complete": False,
        "dead_end": False,
    }


def _load_file(path: Path, playthrough_id: str) -> dict:
    default = _empty_state(playthrough_id)
    if not path.is_file():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        return {
            "id": _clean_id(playthrough_id),
            "name": _trim_text(data.get("name") or default["name"], 80) or default["name"],
            "inputs": str(data.get("inputs") or ""),
            "target": str(data.get("target") or "port"),
            "clock": _clean_clock(data.get("clock")),
            "vtime": bool(data.get("vtime", False)),
            "dev_boot": bool(data.get("dev_boot", False)),
            "milestones": list(data.get("milestones") or []),
            "notes": [str(n) for n in (data.get("notes") or []) if str(n).strip()],
            "issues": [i for i in (data.get("issues") or []) if isinstance(i, dict)],
            "complete": bool(data.get("complete", False)),
            "dead_end": bool(data.get("dead_end", False)),
        }
    except (OSError, ValueError):
        return default


def _project(net, slug: str):
    if net.fork_slug(slug):
        raise NetworkError("Playthrough scripting is for ROM projects.")
    proj = net._project(slug)
    if not net.is_rom(proj):
        raise NetworkError("Playthrough scripting is for ROM projects.")
    return proj


def list_playthroughs(net, slug: str) -> list[dict]:
    """List all saved playthroughs for a project (default `script.json` plus any named `runs/<id>.json`)."""
    with net.progress.view():
        proj = _project(net, slug)
    root = Path(proj["root"])
    out: list[dict] = []
    default_path = script_file(root, DEFAULT_ID)
    if default_path.is_file():
        out.append(_load_file(default_path, DEFAULT_ID))
    rdir = runs_folder(root)
    if rdir.is_dir():
        for p in sorted(rdir.glob("*.json")):
            pid = p.stem.lower()
            if _ID_RE.match(pid) and pid != DEFAULT_ID:
                out.append(_load_file(p, pid))
    return out


def read(net, slug: str, playthrough_id: str = DEFAULT_ID) -> dict:
    """Read a saved playthrough's script, milestones, persistent notes, and visual issues."""
    with net.progress.view():
        proj = _project(net, slug)
    pid = _clean_id(playthrough_id)
    return _load_file(script_file(Path(proj["root"]), pid), pid)


def store(net, slug: str, data: dict, playthrough_id: str = DEFAULT_ID, *, publish: bool = True) -> dict:
    """Atomically write a playthrough's state to disk."""
    with net.progress.view():
        proj = _project(net, slug)
    pid = _clean_id(playthrough_id or data.get("id"))
    payload = {
        "id": pid,
        "name": _trim_text(data.get("name") or (DEFAULT_NAME if pid == DEFAULT_ID else pid), 80),
        "inputs": str(data.get("inputs") or ""),
        "target": str(data.get("target") or "port"),
        "clock": _clean_clock(data.get("clock")),
        "vtime": bool(data.get("vtime", False)),
        "dev_boot": bool(data.get("dev_boot", False)),
        "milestones": list(data.get("milestones") or []),
        "notes": [str(n) for n in (data.get("notes") or []) if str(n).strip()],
        "issues": [i for i in (data.get("issues") or []) if isinstance(i, dict)],
        "complete": bool(data.get("complete", False)),
        "dead_end": bool(data.get("dead_end", False)),
    }
    path = script_file(Path(proj["root"]), pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    if publish:
        from ..app import playthrough_saves
        playthrough_saves.saved(net, slug)
    return payload


def create(net, slug: str, name: str, *, base_id: str = "", dev_boot: bool | None = None) -> dict:
    """Create a new named playthrough (optionally cloning starting inputs/notes from `base_id`)."""
    clean_name = _trim_text(name, 80)
    if len(clean_name) < 2:
        raise NetworkError("Give the new playthrough a name (at least 2 characters).")
    existing = {p["id"] for p in list_playthroughs(net, slug)}
    pid = DEFAULT_ID if (not existing and not base_id) else _slugify_id(clean_name, existing | {DEFAULT_ID})
    state = read(net, slug, base_id) if base_id else _empty_state(pid, clean_name)
    state["id"] = pid
    state["name"] = clean_name
    if dev_boot is not None:
        state["dev_boot"] = bool(dev_boot)
    if state["dev_boot"]:
        from . import dev_boot as dev_boot_mod
        if not dev_boot_mod.read(net, slug)["recipe"]:
            raise NetworkError(
                "This game has no dev boot yet: Porting → Dev boot → Find the dev boot starts an agent that "
                "finds one and records it once a run proves it reaches gameplay."
            )
    state["complete"] = False
    state["dead_end"] = False
    return store(net, slug, state, playthrough_id=pid)


def rename(net, slug: str, playthrough_id: str, new_name: str) -> dict:
    """Rename an existing playthrough (keeps its stable id so active agents stay bound)."""
    clean_name = _trim_text(new_name, 80)
    if len(clean_name) < 2:
        raise NetworkError("Playthrough name must be at least 2 characters.")
    pid = _clean_id(playthrough_id)
    state = read(net, slug, pid)
    state["name"] = clean_name
    return store(net, slug, state, playthrough_id=pid)


def reset(net, slug: str, playthrough_id: str = DEFAULT_ID) -> dict:
    """Clear/delete a saved playthrough."""
    with net.progress.view():
        proj = _project(net, slug)
    pid = _clean_id(playthrough_id)
    path = script_file(Path(proj["root"]), pid)
    path.unlink(missing_ok=True)
    from ..app import playthrough_saves
    playthrough_saves.saved(net, slug)
    return _empty_state(pid)


def parse_recording(path: Path) -> dict:
    """Parse a host `PORT_INPUT_RECORD` file (`<vi>:<token>:<live>`) into a clean `PORT_INPUT` script."""
    raw_entries: list[tuple[int, str, bool]] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.strip().split(":")
            if len(parts) < 2:
                continue
            try:
                vi = int(parts[0])
            except ValueError:
                continue
            token = parts[1].strip() or "-"
            live = len(parts) >= 3 and parts[2].strip() == "1"
            if vi < 0:
                continue
            if raw_entries and raw_entries[-1][0] == vi:
                raw_entries[-1] = (vi, token, raw_entries[-1][2] or live)
            else:
                raw_entries.append((vi, token, live))

    cleaned: list[tuple[int, str, bool]] = []
    for vi, token, live in raw_entries:
        if cleaned and cleaned[-1][1] == token:
            continue
        cleaned.append((vi, token, live))

    if cleaned and cleaned[-1][1] != "-":
        cleaned.append((cleaned[-1][0] + 1, "-", cleaned[-1][2]))

    live_events = sum(1 for _, _, live in cleaned if live)
    first_live_vi = next((vi for vi, _, live in cleaned if live), None)
    max_vi = cleaned[-1][0] if cleaned else 0

    parts_out: list[str] = []
    total_len = 0
    for vi, token, _ in cleaned:
        piece = f"{vi}:{token}"
        add_len = len(piece) + (1 if parts_out else 0)
        if total_len + add_len > MAX_INPUT_CHARS:
            break
        parts_out.append(piece)
        total_len += add_len

    return {
        "inputs": ",".join(parts_out),
        "events": len(parts_out),
        "live_events": live_events,
        "first_live_vi": first_live_vi,
        "max_vi": max_vi,
    }


def trim_inputs_before(inputs: str, start_vi: int) -> str:
    """Keep only scripted input transitions strictly before `start_vi`, releasing held buttons at `start_vi`."""
    if start_vi <= 0 or not str(inputs or "").strip():
        return ""
    kept: list[tuple[int, str]] = []
    for raw in str(inputs).replace("\n", ",").split(","):
        part = raw.strip()
        if not part or ":" not in part:
            continue
        vi_s, tok = part.split(":", 1)
        try:
            vi = int(vi_s.strip())
        except ValueError:
            continue
        if vi < start_vi:
            kept.append((vi, tok.strip() or "-"))
    if kept and kept[-1][1] != "-":
        kept.append((start_vi, "-"))
    return ",".join(f"{vi}:{tok}" for vi, tok in kept)


_SAVED_PREFIX_RE = re.compile(r"^SAVED(?:@(\d+))?(?:[,\n]\s*(.*))?$", re.IGNORECASE | re.DOTALL)


def expand_saved_prefix(net, slug: str, inputs: str, *, playthrough_id: str = DEFAULT_ID) -> str:
    """Expand leading `SAVED` or `SAVED@<vi>` shorthand using the playthrough's saved script."""
    raw = str(inputs or "").strip()
    if not raw:
        return ""
    m = _SAVED_PREFIX_RE.match(raw)
    if not m:
        return raw
    base = read(net, slug, playthrough_id)["inputs"]
    if m.group(1) is not None:
        cutoff = int(m.group(1))
        if cutoff > MAX_VI:
            raise NetworkError(f"`SAVED@{cutoff}` exceeds max VI {MAX_VI}.")
        base = trim_inputs_before(base, cutoff)
    tail = (m.group(2) or "").strip().lstrip(",").strip()
    if base and tail:
        return f"{base},{tail}"
    return base or tail


def save_recording(
    net,
    slug: str,
    path: Path,
    *,
    playthrough_id: str = DEFAULT_ID,
    extend: bool = False,
    start_vi: int = 0,
) -> dict:
    """Save a finished human play recording into a playthrough JSON (preserving prior milestones when extending)."""
    pid = _clean_id(playthrough_id)
    parsed = parse_recording(path)
    saved = read(net, slug, pid)
    if parsed["live_events"] == 0:
        return {
            "saved": False,
            "reason": "No new button or stick inputs were pressed before stopping.",
            "playthrough_id": pid,
            "name": saved["name"],
            **parsed,
        }

    saved["inputs"] = parsed["inputs"]
    saved["target"] = "port"
    saved["complete"] = False
    saved["dead_end"] = False
    if extend and parsed["first_live_vi"] is not None:
        cutoff = min(parsed["first_live_vi"], start_vi) if start_vi > 0 else parsed["first_live_vi"]
        saved["milestones"] = [m for m in (saved.get("milestones") or []) if int(m.get("vi") or 0) <= cutoff]
    elif not extend:
        saved["milestones"] = []

    note = (
        f"Human recorded {parsed['live_events']} input changes up to VI {parsed['max_vi']}. "
        f"Continue exploring from around VI {parsed['max_vi']}."
    )
    notes = [n for n in (saved.get("notes") or []) if not n.startswith("Human recorded ")]
    notes.append(note)
    saved["notes"] = notes[-40:]

    stored = store(net, slug, saved, playthrough_id=pid)
    return {
        "saved": True,
        "playthrough_id": stored["id"],
        "name": stored["name"],
        "playthrough": stored,
        **parsed,
    }


def _trim_text(text: str, limit: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut if len(cut) >= limit // 2 else clean[:limit - 1]) + "…"


NOTE_KINDS = ("goal", "timing", "input", "state", "softlock", "blocked", "mismatch", "dead_end")
_NOTE_KIND_RE = re.compile(r"^\[(" + "|".join(NOTE_KINDS) + r")\] ")


def note_kind(note: str) -> tuple[str, str]:
    """Split a saved note into (kind, text); notes saved without a kind are \"\" (plain)."""
    m = _NOTE_KIND_RE.match(note)
    return (m.group(1), note[m.end():]) if m else ("", note)


def add_note(net, slug: str, note: str, *, playthrough_id: str = DEFAULT_ID, kind: str = "") -> dict:
    """Persist a concise playthrough finding (controls, menu timings, RAM states) across context compaction.

    `kind` files it under a heading in the agents' brief: goal (the one next goal: a new one replaces the old),
    timing, input, state, softlock, blocked (a milestone given up on, and why) or mismatch (port vs emulator)."""
    kind = str(kind or "").strip().lower()
    if kind and kind not in NOTE_KINDS:
        raise NetworkError(f"Note kind must be one of {', '.join(NOTE_KINDS)} (or empty).")
    text = _trim_text(note, 600)
    if len(text) < 5:
        raise NetworkError("Write a concise factual note (at least 5 characters).")
    if kind:
        text = f"[{kind}] {text}"
    saved = read(net, slug, playthrough_id)
    notes = [n for n in saved.get("notes") or [] if n != text and not (kind == "goal" and note_kind(n)[0] == "goal")]
    notes.append(text)
    # a goal, dead_end and the blocked list must never be pushed out by a pile of plain notes
    keep = [n for n in notes if note_kind(n)[0] in ("goal", "blocked", "dead_end")]
    rest = [n for n in notes if note_kind(n)[0] not in ("goal", "blocked", "dead_end")]
    saved["notes"] = (rest[-30:] + keep[-10:]) if keep else rest[-40:]
    if kind == "dead_end":
        saved["dead_end"] = True
    return store(net, slug, saved, playthrough_id=playthrough_id)


VALID_SEVERITIES = frozenset({"low", "medium", "high"})


def add_visual_issue(
    net,
    slug: str,
    title: str,
    description: str,
    vi: int,
    inputs: str = "",
    severity: str = "medium",
    *,
    playthrough_id: str = DEFAULT_ID,
) -> dict:
    """Record a potential rendering/visual bug spotted in screenshots for future port investigation."""
    from . import screenshot_sheet

    clean_title = _trim_text(title, 120)
    clean_desc = _trim_text(description, 600)
    if len(clean_title) < 3 or len(clean_desc) < 8:
        raise NetworkError("Provide a short `title` and a `description` (at least 8 characters) of the visual issue.")
    if not isinstance(vi, int) or isinstance(vi, bool) or vi < 0 or vi > MAX_VI:
        raise NetworkError(f"`vi` must be an integer between 0 and {MAX_VI}.")
    sev = str(severity or "medium").strip().lower()
    if sev not in VALID_SEVERITIES:
        raise NetworkError("`severity` must be 'low', 'medium', or 'high'.")
    pid = _clean_id(playthrough_id)
    expanded = expand_saved_prefix(net, slug, inputs, playthrough_id=pid) if str(inputs or "").strip() else read(net, slug, pid)["inputs"]
    norm_inputs = _normalize_inputs(expanded) if expanded else ""

    with net.progress.view():
        proj = _project(net, slug)
    root = Path(proj["root"])
    snapshot_name = ""
    sheet = screenshot_sheet.sheet_path(root)
    if sheet is not None:
        prefix = "" if pid == DEFAULT_ID else f"{pid}_"
        dest = folder(root) / f"{prefix}issue_vi{vi}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(sheet, dest)
            snapshot_name = dest.name
        except OSError:
            snapshot_name = ""

    entry = {
        "title": clean_title,
        "description": clean_desc,
        "vi": vi,
        "inputs": norm_inputs,
        "severity": sev,
        "snapshot": snapshot_name,
        "at": round(time.time(), 1),
    }
    saved = read(net, slug, pid)
    issues = [
        i for i in saved.get("issues") or []
        if not (str(i.get("title") or "").lower() == clean_title.lower() and i.get("vi") == vi)
    ]
    issues.append(entry)
    saved["issues"] = issues[-50:]
    store(net, slug, saved, playthrough_id=pid)
    return {"issue": entry, "total": len(saved["issues"])}


def infer_width(c_type: str = "", size: int = 0) -> int | str:
    """Infer a scalar RAM read format from a global's C type or byte size."""
    t = (c_type or "").strip().lower()
    base = t.split("[", 1)[0].strip()
    if base in ("f32", "float"):
        return "f32"
    if base in ("u8", "unsigned char"):
        return "u8"
    if base in ("s8", "char", "i8", "bool", "signed char"):
        return "s8"
    if base in ("u16", "unsigned short"):
        return "u16"
    if base in ("s16", "short", "i16", "signed short"):
        return "s16"
    if base in ("u32", "unsigned int", "unsigned long", "size_t") or "*" in base:
        return "u32"
    if base in ("s32", "int", "long", "i32"):
        return "s32"
    if size == 1:
        return "u8"
    if size == 2:
        return "s16"
    return "s32"


STATE_KEYWORDS = (
    "mode", "state", "menu", "screen", "level", "stage", "player", "cursor",
    "select", "score", "health", "pos", "frame", "timer", "input", "pad", "scene", "task",
)


def _state_score(name: str, desc: str) -> int:
    hay = f"{name} {desc}".lower()
    return sum(1 for kw in STATE_KEYWORDS if kw in hay)


def list_globals(net, slug: str, query: str = "", limit: int = 25, polished_only: bool = False) -> list[dict]:
    """List polished (and optionally other named) data globals for RAM-guided scripting.

    Supports space-separated multi-keyword OR queries (e.g. `menu state title level`), ranking rows that match more
    keywords first and deprioritizing auto-cataloged SDK globals (`type_source='sdk'`).
    """
    with net.progress.view():
        proj = _project(net, slug)
        rows = net.project_store(proj["id"]).all(
            "SELECT s.name, s.address, s.size, s.kind, s.c_type, s.type_source, s.description, s.polished "
            "FROM symbols s WHERE s.project_id=? AND s.kind<>'func' AND s.kind<>'jtbl' "
            "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=s.project_id AND f.name=s.name) "
            "ORDER BY COALESCE(s.polished, 0) DESC, (s.type_source='sdk') ASC, (s.description IS NOT NULL) DESC, s.address",
            proj["id"],
        )
    terms = [t for t in (query or "").strip().lower().split() if t]
    scored = []
    for r in rows:
        is_polished = bool(r["polished"])
        if polished_only and not is_polished:
            continue
        name = r["name"]
        orig = f"D_{r['address']:08X}"
        desc = r["description"] or ""
        c_type = r["c_type"] or ""
        is_sdk = (r["type_source"] or "") == "sdk"
        hay = f"{name} {orig} {r['address']:08x} {desc} {c_type}".lower()
        hits = sum(1 for t in terms if t in hay) if terms else 0
        if terms and hits == 0:
            continue
        scored.append((
            -hits,
            0 if is_polished else 1,
            1 if is_sdk else 0,
            -_state_score(name, desc) if not terms else 0,
            r["address"],
            {
                "name": name,
                "original": orig,
                "address": r["address"],
                "size": r["size"] or 0,
                "c_type": c_type,
                "width": infer_width(c_type, r["size"] or 0),
                "description": desc,
                "polished": is_polished,
                "sdk": is_sdk,
            },
        ))
    scored.sort(key=lambda item: item[:5])
    cap = max(1, min(int(limit), 60))
    return [item[5] for item in scored[:cap]]


def _resolve_symbol_or_addr(store, project_id: int, spec: str) -> dict:
    raw = str(spec or "").strip()
    if not raw:
        raise NetworkError("Global name or hex address cannot be empty.")
    row = globals_view.resolve_global(store, project_id, raw)
    if row is not None:
        return {
            "name": row["name"],
            "address": row["address"],
            "width": infer_width(row["c_type"] or "", row["size"] or 0),
            "c_type": row["c_type"] or "",
            "description": row["description"] or "",
        }
    if re.fullmatch(r"(?:0[xX])?[0-9A-Fa-f]{8}", raw):
        addr = int(raw, 16)
        return {"name": f"0x{addr:08X}", "address": addr, "width": "s32", "c_type": "", "description": ""}
    raise NetworkError(f"`{raw}` is not a known global symbol or 8-digit hex address.")


def resolve_watch(net, slug: str, specs: list[str] | None) -> list[dict]:
    """Resolve a list of global names/addresses to watch; defaults to polished globals when empty."""
    with net.progress.view():
        proj = _project(net, slug)
        store = net.project_store(proj["id"])
        if not specs:
            polished = list_globals(net, slug, limit=16, polished_only=True)
            return [
                {
                    "name": g["name"],
                    "address": g["address"],
                    "width": g["width"],
                    "c_type": g["c_type"],
                    "description": g["description"],
                }
                for g in polished
            ]
        out = []
        seen = set()
        for item in specs[:MAX_WATCH]:
            info = _resolve_symbol_or_addr(store, proj["id"], item)
            if info["address"] not in seen:
                seen.add(info["address"])
                out.append(info)
        return out


def read_ram_value(ram: bytes, address: int, width: int | str = "s32", big_endian: bool = True) -> int | float | None:
    """Read a scalar integer or float from a RAM dump at a virtual/physical address."""
    spec = VALID_WIDTHS.get(width)
    if spec is None:
        raise NetworkError(f"Unsupported width `{width}`; choose one of 1, 2, 4, s8, u8, s16, u16, s32, u32, f32.")
    fmt, nbytes = spec
    offset = int(address) & 0x00FFFFFF
    if offset < 0 or offset + nbytes > len(ram):
        return None
    endian = ">" if big_endian else "<"
    val = struct.unpack_from(endian + fmt, ram, offset)[0]
    if fmt == "f":
        return None if (math.isnan(val) or math.isinf(val)) else round(float(val), 4)
    return int(val)


def parse_checks(net, slug: str, checks: list[dict]) -> list[dict]:
    """Validate and resolve RAM assertion dicts: {symbol|address, op, value, width?}."""
    if not isinstance(checks, list) or not checks:
        raise NetworkError("Provide at least one RAM check: [{symbol, op, value, width?}].")
    if len(checks) > MAX_WATCH:
        raise NetworkError(f"At most {MAX_WATCH} RAM checks per milestone.")
    with net.progress.view():
        proj = _project(net, slug)
        store = net.project_store(proj["id"])
        parsed = []
        for idx, item in enumerate(checks):
            if not isinstance(item, dict):
                raise NetworkError(f"Check #{idx + 1} must be an object.")
            sym_spec = item.get("symbol") if item.get("symbol") not in (None, "") else item.get("address")
            if isinstance(sym_spec, int):
                sym_spec = f"0x{sym_spec:08X}"
            resolved = _resolve_symbol_or_addr(store, proj["id"], str(sym_spec or ""))
            op = str(item.get("op") or "==").strip()
            if op not in VALID_OPS:
                raise NetworkError(f"Check #{idx + 1}: op must be one of {', '.join(sorted(VALID_OPS))}.")
            width = item.get("width", resolved["width"])
            if width not in VALID_WIDTHS:
                raise NetworkError(f"Check #{idx + 1}: unsupported width `{width}`.")
            if "value" not in item or not isinstance(item["value"], (int, float)) or isinstance(item["value"], bool):
                raise NetworkError(f"Check #{idx + 1}: numeric `value` is required.")
            val = float(item["value"]) if width == "f32" else int(item["value"])
            parsed.append({
                "symbol": resolved["name"],
                "address": resolved["address"],
                "width": width,
                "op": op,
                "value": val,
            })
        return parsed


def evaluate_checks(ram: bytes, checks: list[dict], big_endian: bool = True) -> tuple[bool, list[dict]]:
    """Evaluate parsed RAM checks against a RAM dump."""
    results = []
    all_ok = True
    for c in checks:
        actual = read_ram_value(ram, c["address"], c["width"], big_endian=big_endian)
        expected = c["value"]
        op = c["op"]
        if actual is None:
            passed = False
        elif op == "==":
            passed = abs(actual - expected) < 1e-3 if c["width"] == "f32" else actual == expected
        elif op == "!=":
            passed = abs(actual - expected) >= 1e-3 if c["width"] == "f32" else actual != expected
        elif op == ">":
            passed = actual > expected
        elif op == ">=":
            passed = actual >= expected
        elif op == "<":
            passed = actual < expected
        elif op == "<=":
            passed = actual <= expected
        else:
            passed = False
        if not passed:
            all_ok = False
        results.append({**c, "actual": actual, "passed": passed})
    return all_ok, results


def _normalize_inputs(inputs: str) -> str:
    """Validate and normalize a controller script like `120:START,150:,240:A+SX=60,260:`.

    Each comma-separated entry must be `<numeric_vi>:<buttons>` in ascending VI order (empty after `:` releases all
    inputs). Rejects literal `vi:` prefixes, unknown button names, and out-of-order VIs with actionable messages.
    """
    text = str(inputs or "").strip().replace("\n", ",")
    if len(text) > MAX_INPUT_CHARS:
        raise NetworkError(f"Controller script exceeds {MAX_INPUT_CHARS} characters.")
    if not text:
        return ""
    cleaned: list[str] = []
    prev_vi = -1
    for raw in text.split(","):
        item = raw.strip()
        if not item:
            continue
        if ":" not in item:
            raise NetworkError(
                f"Invalid controller script entry `{item}`: expected `<number>:<buttons>` "
                "(example: `120:START,150:,240:A,260:`)."
            )
        vi_s, rest = item.split(":", 1)
        vi_s = vi_s.strip()
        if not re.fullmatch(r"\d+", vi_s):
            raise NetworkError(
                f"Invalid controller script entry `{item}`: put a numeric VI before `:` "
                "(example: `120:START,150:,240:A,260:`, NOT literal `vi:`)."
            )
        vi = int(vi_s)
        if vi > MAX_VI:
            raise NetworkError(f"Controller script VI {vi} exceeds maximum {MAX_VI}.")
        if vi < prev_vi:
            raise NetworkError(
                f"Controller script VIs must be in non-decreasing order (`{vi}` came after `{prev_vi}`)."
            )
        prev_vi = vi
        rest = rest.strip()
        if rest == "-":
            rest = ""
        if rest:
            tokens = [t.strip().upper() for t in rest.split("+") if t.strip()]
            for tok in tokens:
                if tok in VALID_BUTTONS:
                    continue
                if m := _STICK_RE.match(tok):
                    val = int(m.group(1))
                    if -128 <= val <= 127:
                        continue
                    raise NetworkError(f"Stick value `{tok}` out of range (-128..127).")
                raise NetworkError(
                    f"Unknown button `{tok}` in `{item}`. Valid buttons: {', '.join(sorted(VALID_BUTTONS))}, "
                    "plus SX=<n> and SY=<n> (-128..127)."
                )
            cleaned.append(f"{vi}:{'+'.join(tokens)}")
        else:
            cleaned.append(f"{vi}:")
    return ",".join(cleaned)


def _normalize_vis(sample_vis: list[int]) -> list[int]:
    if not isinstance(sample_vis, list) or not sample_vis:
        raise NetworkError("Provide 1 to 16 VI sample points (e.g. [120, 240, 360]).")
    if len(sample_vis) > MAX_SAMPLES:
        raise NetworkError(f"At most {MAX_SAMPLES} VI sample points per run.")
    clean = []
    for v in sample_vis:
        if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > MAX_VI:
            raise NetworkError(f"Each VI must be an integer between 1 and {MAX_VI}.")
        clean.append(v)
    return sorted(set(clean))


_UNTIL_RE = re.compile(
    r"^until\(\s*([A-Za-z_][\w.]*|0[xX][0-9A-Fa-f]{8})\s*(==|!=|>=|<=|>|<)\s*(-?(?:0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?))"
    r"\s*(?:;\s*(?:max=)?(\d+))?\s*\)$"
)
WAIT_STRIDE = 16  # coarse step while waiting for a condition; the hit is then refined to the exact VI
WAIT_DEFAULT_MAX = 1800  # VIs a condition may take (30 s) unless the entry says `;max=N`


def is_conditional(inputs: str) -> bool:
    """True when a script uses `until(SYMBOL OP VALUE[;max=N]):BUTTONS` or relative `+N:BUTTONS` entries."""
    return any(
        e.strip().startswith(("until(", "+"))
        for e in str(inputs or "").replace("\n", ",").split(",")
    )


def _number(text: str) -> int | float:
    if "." in text:
        return float(text)
    try:
        return int(text, 0)
    except ValueError:
        return int(text, 10)


def _wait_until(net, slug, match, prefix: str, start: int, runner, big_endian: bool) -> int:
    sym, op, raw, max_vis = match.groups()
    check = parse_checks(net, slug, [{"symbol": sym, "op": op, "value": _number(raw)}])
    limit = min(MAX_VI, start + int(max_vis or WAIT_DEFAULT_MAX))
    first = max(1, start)
    prev: int | None = None
    last_seen = None
    while first <= limit:
        pts = list(range(first, min(first + WAIT_STRIDE * MAX_SAMPLES, limit + 1), WAIT_STRIDE))
        dumps = runner(prefix, pts)
        for v in pts:
            ram = dumps.get(v)
            if not ram:
                raise NetworkError(f"The run produced no RAM dump at VI {v} while waiting for `{sym} {op} {raw}`.")
            ok, res = evaluate_checks(ram, check, big_endian=big_endian)
            last_seen = res[0]["actual"]
            if not ok:
                prev = v
                continue
            between = list(range(prev + 1, v)) if prev is not None else []
            if between:
                fine = runner(prefix, between)
                for w in between:
                    fram = fine.get(w)
                    if fram and evaluate_checks(fram, check, big_endian=big_endian)[0]:
                        return w
            return v
        first = (prev if prev is not None else first) + WAIT_STRIDE
    raise NetworkError(
        f"`{sym} {op} {raw}` was not true by VI {limit} (last value {last_seen}). Check the symbol, the value and "
        f"the inputs before it, or raise the wait with `;max=N`."
    )


def expand_script(net, slug: str, inputs: str, runner, big_endian: bool = True) -> tuple[str, list[str]]:
    """Turn a conditional script into the absolute-VI script the port and emulator take.

    Entries: `120:START` (absolute VI), `+30:A` (30 VIs after the previous entry), and
    `until(gMenuState==2;max=600):A` (the first VI at or after the previous entry where the RAM check holds; found by
    running the script so far and sampling, then refining to the exact VI). Returns (script, what was resolved)."""
    text = str(inputs or "").strip().replace("\n", ",")
    resolved: list[str] = []
    notes: list[str] = []
    clock = 0
    for item in (e.strip() for e in text.split(",")):
        if not item:
            continue
        if ":" not in item:
            raise NetworkError(
                f"Invalid controller script entry `{item}`: expected `<number>:<buttons>`, `+<n>:<buttons>` "
                "or `until(<symbol> <op> <value>):<buttons>`."
            )
        head, rest = item.split(":", 1)
        head = head.strip()
        if head.startswith("until("):
            m = _UNTIL_RE.match(head)
            if not m:
                raise NetworkError(
                    f"Invalid wait `{head}`: write `until(gSymbol==3)` or `until(gSymbol>=3;max=600)` "
                    "(ops: == != > >= < <=; value a number)."
                )
            prefix = _normalize_inputs(",".join(resolved))
            hit = _wait_until(net, slug, m, prefix, clock, runner, big_endian)
            notes.append(f"`{head}` resolved to VI {hit}")
            clock = hit
        elif head.startswith("+"):
            if not re.fullmatch(r"\+\d+", head):
                raise NetworkError(f"Invalid relative entry `{item}`: write `+<number of VIs>:<buttons>`.")
            clock += int(head[1:])
        elif re.fullmatch(r"\d+", head):
            clock = int(head)
        else:
            raise NetworkError(
                f"Invalid controller script entry `{item}`: put a numeric VI before `:` "
                "(example: `120:START,150:,240:A,260:`, NOT literal `vi:`)."
            )
        resolved.append(f"{clock}:{rest.strip()}")
    return _normalize_inputs(",".join(resolved)), notes


def expand_sample_range(spec: str) -> list[int]:
    """`100-400/20` -> [100, 120, ... 400]; `100-400` picks a step that gives at most 16 points."""
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*(?:/\s*(\d+))?\s*", str(spec or ""))
    if not m:
        raise NetworkError("`sample_range` must look like `100-400/20` (start-end/step).")
    lo, hi = int(m.group(1)), int(m.group(2))
    if hi < lo:
        raise NetworkError("`sample_range` end must not be before its start.")
    step = int(m.group(3) or max(1, math.ceil((hi - lo) / (MAX_SAMPLES - 1))))
    if step < 1:
        raise NetworkError("`sample_range` step must be at least 1.")
    points = list(range(lo, hi + 1, step))
    if len(points) > MAX_SAMPLES:
        raise NetworkError(
            f"`sample_range` {spec} gives {len(points)} points; at most {MAX_SAMPLES} (use a step of "
            f"{math.ceil((hi - lo) / (MAX_SAMPLES - 1))} or more)."
        )
    return points


PAGE = 4096


def _pages_changed(a: bytes, b: bytes) -> int:
    return sum(1 for off in range(0, min(len(a), len(b)), PAGE) if a[off:off + PAGE] != b[off:off + PAGE])


def _prepare(net, slug, inputs, runner_factory, big_endian, *, playthrough_id: str = DEFAULT_ID) -> tuple[str, list[str], object]:
    """Validate (and, for a conditional script, resolve) `inputs`; returns (script, notes, runner or None)."""
    inputs = expand_saved_prefix(net, slug, inputs, playthrough_id=playthrough_id)
    if not is_conditional(inputs):
        return _normalize_inputs(inputs), [], None
    runner = runner_factory()
    script, notes = expand_script(net, slug, inputs, runner, big_endian=big_endian)
    return script, notes, runner


def port_runner(net, slug: str, *, use_dev_boot: bool = False, log=print):
    """Build (reusing cache) and return a callable `run(inputs, points) -> {vi: ram_bytes}` for the PC/Wasm port."""
    from . import frame_compare
    from .wasm import build, play

    repo, cfg, rom = play.game(net, slug)
    program = build.build(
        repo, console=cfg.get("platform", "n64"), log=log, runtime_image=rom, **play.inputs(net, slug, log)
    )
    work = program.parent / "playthrough-work"
    work.mkdir(exist_ok=True)
    dev_boot_env = {}
    if use_dev_boot:
        from . import dev_boot as dev_boot_mod
        dev_boot_env = dev_boot_mod.environment(net, slug, work)

    stderr_log = work / "port.log"

    def run(inputs: str, points: list[int]) -> dict[int, bytes]:
        env = {
            "PORT_SAVE": str(work / "game.eep"),
            "PORT_SRAM": str(work / "game.sra"),
            "PORT_FLASH": str(work / "game.fla"),
            "PORT_SAMPLE": "1",
            **dev_boot_env,
        }
        if points:
            # Fast-forward straight to the furthest sample VI instead of waiting in real time.
            env["PORT_FAST_FORWARD_UNTIL"] = str(max(points))
        if memory := (cfg.get("rom") or {}).get("memory_size"):
            env["PORT_MEMSIZE"] = str(memory)
        for name in ("game.eep", "game.sra", "game.fla", "port.log"):
            (work / name).unlink(missing_ok=True)
        dumps = frame_compare.run_port(
            program, rom, list(points), inputs, work, extra_env=env, stderr_path=stderr_log
        )
        return {n: p.read_bytes() for n, p in dumps.items()}

    run.last_stderr = lambda: stderr_log.read_text(encoding="utf-8", errors="replace") if stderr_log.is_file() else ""
    return run


def _summarize_port_stderr(text: str, limit: int = 12) -> list[str]:
    """Collapse repetitive host stderr lines (dropping raw atos commands) into a compact diagnostic tail."""
    if not text:
        return []
    grouped: list[list] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("atos -o ") or line.startswith("DMA "):
            continue
        if grouped and grouped[-1][0] == line:
            grouped[-1][1] += 1
        else:
            grouped.append([line, 1])
    out: list[str] = []
    for line, count in grouped[-limit:]:
        out.append(f"{line} (×{count})" if count > 1 else line)
    return out


def _project_rom_path(net, proj) -> Path | None:
    """Resolve the project's original ROM file the same way port/wasm/play.py does."""
    cfg = net.cfg(proj) if hasattr(net, "cfg") else json.loads(proj["config"] or "{}")
    rom_cfg = cfg.get("rom") or {}
    if rel := rom_cfg.get("file"):
        candidate = Path(proj["root"]) / rel
        if candidate.is_file():
            return candidate
    for raw in (cfg.get("rom_path"), rom_cfg.get("path")):
        if raw:
            candidate = Path(raw)
            if candidate.is_file():
                return candidate
    return None


def emulator_runner(net, slug: str, expansion_pak: bool = False, *, use_dev_boot: bool = False, log=print):
    """Return a callable `run(inputs, points) -> {vi: ram_bytes}` using the console's reference emulator."""
    with net.progress.view():
        proj = _project(net, slug)
        console = net.console(proj)
    emu = getattr(console, "emulator", None)
    if emu is None:
        raise NetworkError(f"{console.name} has no reference emulator configured.")
    rom_path = _project_rom_path(net, proj)
    if rom_path is None:
        raise NetworkError("Original ROM file not found for this project.")
    patches: dict[int, int] | None = None
    writes: tuple = ()
    if use_dev_boot:
        from . import dev_boot as dev_boot_mod
        recipe = dev_boot_mod.read(net, slug)["recipe"]
        if not recipe:
            raise NetworkError(
                "This game has no dev boot yet: Porting → Dev boot → Find the dev boot starts an agent that "
                "finds one and records it once a run proves it reaches gameplay."
            )
        p_map, w_list = dev_boot_mod.emulator_start(recipe)
        patches = p_map or None
        writes = tuple(w_list)

    def run(inputs: str, points: list[int]) -> dict[int, bytes]:
        with tempfile.TemporaryDirectory(prefix="playthrough-emu-") as td:
            dump_paths = {vi: Path(td) / f"vi_{vi}.ram" for vi in points}
            emu_kwargs = {
                "inputs": inputs,
                "dumps": dump_paths,
                "expansion_pak": expansion_pak,
            }
            if patches:
                emu_kwargs["patches"] = patches
            if writes:
                emu_kwargs["writes"] = writes
            emu.run(rom_path, max(points) + 1, **emu_kwargs)
            return {vi: p.read_bytes() for vi, p in dump_paths.items() if p.is_file()}

    return run


def _pick_runner(net, slug: str, target: str, expansion_pak: bool = False, *, use_dev_boot: bool = False, run=None, log=print):
    if run is not None:
        return run
    if target == "emulator":
        return emulator_runner(net, slug, expansion_pak=expansion_pak, use_dev_boot=use_dev_boot, log=log)
    if target == "port":
        return port_runner(net, slug, use_dev_boot=use_dev_boot, log=log)
    raise NetworkError("`target` must be 'port' or 'emulator'.")


def test_script(
    net,
    slug: str,
    inputs: str,
    sample_vis: list[int] | None,
    watch_globals: list[str] | None = None,
    *,
    target: str = "port",
    expansion_pak: bool = False,
    run=None,
    log=print,
    sample_range: str = "",
    playthrough_id: str = DEFAULT_ID,
) -> dict:
    """Run a controller script headless, sample RAM at `sample_vis`, and return watched global values & diffs.

    `inputs` may be conditional (`until(...)`, `+N:`: see `expand_script`); `sample_range` (`100-400/20`) adds
    sample points. The result also reports RAM activity between samples and warns when the game looks stuck."""
    with net.progress.view():
        proj = _project(net, slug)
        big_endian = bool(proj["big_endian"])
    wanted = list(sample_vis or []) + (expand_sample_range(sample_range) if sample_range else [])
    points = _normalize_vis(wanted)
    watched = resolve_watch(net, slug, watch_globals)
    use_dev_boot = bool(read(net, slug, playthrough_id).get("dev_boot"))
    cache: list = []

    def runner_factory():
        if not cache:
            cache.append(_pick_runner(net, slug, target, expansion_pak=expansion_pak, use_dev_boot=use_dev_boot, run=run, log=log))
        return cache[0]

    norm_inputs, resolved, _ = _prepare(net, slug, inputs, runner_factory, big_endian, playthrough_id=playthrough_id)
    active_runner = runner_factory()
    dumps = active_runner(norm_inputs, points)

    series: list[dict] = []
    for g in watched:
        vals = {}
        for vi in points:
            ram = dumps.get(vi)
            vals[vi] = read_ram_value(ram, g["address"], g["width"], big_endian=big_endian) if ram else None
        distinct = {v for v in vals.values() if v is not None}
        series.append({**g, "values": vals, "changed": len(distinct) > 1})

    lines = [f"Ran `{target}` to VI {max(points)} (sampled VIs: {', '.join(str(v) for v in points)})."]
    if resolved:
        lines.append("Conditional script resolved: " + "; ".join(resolved) + f".\nAbsolute script: `{norm_inputs}`")
    if not series:
        lines.append("No watched globals (polish some globals first or pass `watch_globals`).")
    else:
        header = "| Global | Address | Type | " + " | ".join(f"VI {v}" for v in points) + " | Changed |"
        sep = "|---|---|---|" + "|".join("---" for _ in points) + "|---|"
        lines.extend(["", header, sep])
        for row in series:
            cells = " | ".join(str(row["values"][v]) if row["values"][v] is not None else "—" for v in points)
            mark = "yes" if row["changed"] else "no"
            lines.append(f"| `{row['name']}` | `0x{row['address']:08X}` | `{row['width']}` | {cells} | {mark} |")

    have = [v for v in points if dumps.get(v)]
    activity = [(b, _pages_changed(dumps[a], dumps[b])) for a, b in zip(have, have[1:])]
    warnings: list[str] = []
    freeze_detected = False
    if activity:
        lines.append("\nRAM activity (4 KiB pages that differ from the previous sample): "
                     + ", ".join(f"VI {v}: {n}" for v, n in activity))
        if all(n == 0 for _, n in activity) or (len(activity) >= 2 and all(n == 0 for _, n in activity[-2:])):
            freeze_detected = True
            lead = (
                "RAM is identical at every sample: the game looks frozen (crashed, or waiting with no timer running)."
                if all(n == 0 for _, n in activity)
                else "RAM stopped changing (0 pages changed across the last consecutive samples): the game looks frozen."
            )
            extra = (
                " Cross-check the same script on target='emulator' and log kind='mismatch' if only the port freezes; "
                "do not spend turns debugging C/port internals since you cannot edit code."
                if target == "port"
                else " Try an earlier branch (`SAVED@<vi>`) or different input."
            )
            warnings.append(
                f"{lead} Always log this with save_playthrough_note(kind='softlock') (include VI and trigger).{extra}"
            )
    if series and len(points) >= 3 and not any(r["changed"] for r in series):
        warnings.append(
            f"No watched global changed over {len(points)} samples: the script may be stuck on a screen that waits "
            "for other input. Try a different button, watch other globals, or use probe_input_effect."
        )
    for w in warnings:
        lines.append(f"\n⚠ {w}")
    if freeze_detected and target == "port":
        get_err = getattr(active_runner, "last_stderr", None)
        diag = _summarize_port_stderr(get_err()) if callable(get_err) else []
        if diag:
            lines.append("\nPort stderr diagnostic tail:\n" + "\n".join(f"  {ln}" for ln in diag))
    return {"target": target, "vis": points, "series": series, "activity": activity, "warnings": warnings,
            "resolved": resolved, "text": "\n".join(lines)}


def _capture_milestone_screenshot(
    net,
    slug: str,
    root: Path,
    norm_inputs: str,
    vi: int,
    playthrough_id: str,
    capture_fn=None,
    use_dev_boot: bool = False,
) -> str:
    """Best-effort 1-frame screenshot at `vi`, copied to `build/playthrough/<prefix>milestone_vi<vi>.png`."""
    from . import screenshot_sheet

    pid = _clean_id(playthrough_id)
    prefix = "" if pid == DEFAULT_ID else f"{pid}_"
    dest = folder(root) / f"{prefix}milestone_vi{vi}.png"
    try:
        fn = capture_fn or screenshot_sheet.capture
        kwargs = {"count": 1, "interval": 0.5, "cols": 1, "inputs": norm_inputs, "from_seconds": vi / 60.0}
        if use_dev_boot:
            kwargs["dev_boot"] = True
        fn(net, slug, **kwargs)
        sheet = screenshot_sheet.sheet_path(root)
        if sheet is None:
            return ""
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sheet, dest)
        return dest.name
    except Exception:  # noqa: BLE001 - screenshot failure must never block a verified milestone
        return ""


def record_milestone(
    net,
    slug: str,
    name: str,
    inputs: str,
    vi: int,
    checks: list[dict],
    note: str = "",
    *,
    final: bool = False,
    target: str = "port",
    expansion_pak: bool = False,
    playthrough_id: str = DEFAULT_ID,
    run=None,
    log=print,
    verify_repeat: int = 2,
    cross_check: bool = False,
    cross_run=None,
    capture_fn=None,
) -> dict:
    """Verify a playthrough milestone's RAM checks at `vi` and save the cumulative script only if all checks pass.

    The check runs `verify_repeat` times and must give the same values each time (a flaky milestone breaks later
    sessions). With `cross_check` the other target (port <-> emulator) runs it too: a difference isn't a refusal, it
    is saved as a `mismatch` note, a lead for port debugging."""
    milestone_name = " ".join(str(name or "").split())[:120]
    if len(milestone_name) < 2:
        raise NetworkError("Give the milestone a short descriptive name (e.g. 'Entered Level 1').")
    if not isinstance(vi, int) or isinstance(vi, bool) or vi < 1 or vi > MAX_VI:
        raise NetworkError(f"`vi` must be an integer between 1 and {MAX_VI}.")
    with net.progress.view():
        proj = _project(net, slug)
        big_endian = bool(proj["big_endian"])
    parsed = parse_checks(net, slug, checks)
    use_dev_boot = bool(read(net, slug, playthrough_id).get("dev_boot"))
    cache: list = []

    def runner_factory():
        if not cache:
            cache.append(_pick_runner(net, slug, target, expansion_pak=expansion_pak, use_dev_boot=use_dev_boot, run=run, log=log))
        return cache[0]

    norm_inputs, resolved, _ = _prepare(net, slug, inputs, runner_factory, big_endian, playthrough_id=playthrough_id)
    runner = runner_factory()
    dumps = runner(norm_inputs, [vi])
    ram = dumps.get(vi)
    if not ram:
        return {
            "accepted": False,
            "results": [],
            "message": f"Refused: the {target} run did not produce a RAM dump at VI {vi}.",
        }
    ok, results = evaluate_checks(ram, parsed, big_endian=big_endian)
    detail_lines = [
        f"- `{r['symbol']}` (0x{r['address']:08X}, {r['width']}): expected {r['op']} {r['value']}, got {r['actual']} "
        f"({'PASS' if r['passed'] else 'FAIL'})"
        for r in results
    ]
    if not ok:
        return {
            "accepted": False,
            "results": results,
            "message": f"Refused milestone `{milestone_name}` at VI {vi} — RAM checks failed:\n" + "\n".join(detail_lines),
        }

    for attempt in range(2, max(1, min(int(verify_repeat or 1), 4)) + 1):
        again = runner(norm_inputs, [vi]).get(vi)
        ok2, results2 = evaluate_checks(again, parsed, big_endian=big_endian) if again else (False, [])
        if not ok2 or [r["actual"] for r in results2] != [r["actual"] for r in results]:
            seen = [r["actual"] for r in results2] or "no RAM dump"
            return {
                "accepted": False,
                "results": results,
                "message": (
                    f"Refused milestone `{milestone_name}` at VI {vi} — not deterministic: run 1 read "
                    f"{[r['actual'] for r in results]}, run {attempt} read {seen}. Wait for a steadier state "
                    "(a menu that has settled, not a transition or an animation), check values that don't depend "
                    "on timing, or add a longer settle before `vi`."
                ),
            }

    extra: list[str] = []
    mismatch_note = ""
    if cross_check:
        other = "emulator" if target == "port" else "port"
        try:
            other_runner = cross_run or _pick_runner(net, slug, other, expansion_pak=expansion_pak, use_dev_boot=use_dev_boot, log=log)
            other_ram = other_runner(norm_inputs, [vi]).get(vi)
            if not other_ram:
                extra.append(f"Cross-check on `{other}` skipped: no RAM dump at VI {vi}.")
            else:
                ok3, res3 = evaluate_checks(other_ram, parsed, big_endian=big_endian)
                if ok3:
                    extra.append(f"✓ Cross-check: `{other}` reads the same at VI {vi}.")
                else:
                    diff = "; ".join(f"{r['symbol']} {other}={r['actual']} (wanted {r['op']} {r['value']})"
                                     for r in res3 if not r["passed"])
                    extra.append(f"⚠ Cross-check: `{other}` differs at VI {vi}: {diff}. A lead for port debugging.")
                    mismatch_note = f"`{milestone_name}` at VI {vi}: {target} passes, {other} differs: {diff}"
        except Exception as exc:  # noqa: BLE001 - the other target may not be installed; the milestone still stands
            extra.append(f"Cross-check on `{other}` skipped: {exc}")

    saved = read(net, slug, playthrough_id)
    shot = ""
    if run is None or capture_fn is not None:
        shot = _capture_milestone_screenshot(
            net, slug, Path(proj["root"]), norm_inputs, vi, playthrough_id, capture_fn=capture_fn, use_dev_boot=use_dev_boot
        )
    entry = {
        "name": milestone_name,
        "vi": vi,
        "checks": parsed,
        "note": " ".join(str(note or "").split())[:500],
        "final": bool(final),
        **({"screenshot": shot} if shot else {}),
    }
    milestones = [m for m in saved["milestones"] if m.get("name") != milestone_name]
    milestones.append(entry)
    milestones.sort(key=lambda m: (m.get("vi", 0), m.get("name", "")))
    saved["inputs"] = norm_inputs
    saved["target"] = target
    saved["milestones"] = milestones
    saved["complete"] = bool(final) or any(m.get("final") for m in milestones)
    saved["dead_end"] = False
    if mismatch_note:
        text = "[mismatch] " + _trim_text(mismatch_note, 560)
        saved["notes"] = [n for n in saved.get("notes") or [] if n != text][-39:] + [text]
    store(net, slug, saved, playthrough_id=playthrough_id)
    head = f"✅ Verified and saved milestone `{milestone_name}` at VI {vi} ({len(milestones)} total)."
    if shot:
        head += f" Saved screenshot `{shot}`."
    if verify_repeat and verify_repeat > 1:
        head += f" Deterministic over {min(int(verify_repeat), 4)} runs."
    if resolved:
        head += "\nConditional script resolved: " + "; ".join(resolved) + f". Saved absolute script: `{norm_inputs}`"
    return {
        "accepted": True,
        "milestone": entry,
        "results": results,
        "message": "\n".join([head, *detail_lines, *extra]),
    }


def _symbol_index(net, slug: str):
    with net.progress.view():
        proj = _project(net, slug)
        rows = net.project_store(proj["id"]).all(
            "SELECT name, address, size, polished FROM symbols WHERE project_id=? AND kind<>'func' AND kind<>'jtbl' "
            "ORDER BY address",
            proj["id"],
        )
    starts = [r["address"] & 0x00FFFFFF for r in rows]
    return starts, rows


def probe_input(
    net,
    slug: str,
    inputs: str,
    button: str,
    at_vi: int,
    *,
    hold: int = 6,
    settle: int = 20,
    target: str = "port",
    expansion_pak: bool = False,
    run=None,
    log=print,
    limit: int = 25,
    playthrough_id: str = DEFAULT_ID,
) -> dict:
    """What does pressing `button` at `at_vi` change in RAM? Two runs of `inputs` (up to `at_vi`): one as is, one
    with `button` held for `hold` VIs; the RAM of both is compared `settle` VIs after the release, and the words that
    differ are named by the project's symbols. Finds the state variables behind a menu without guessing."""
    with net.progress.view():
        proj = _project(net, slug)
        big_endian = bool(proj["big_endian"])
    if not isinstance(at_vi, int) or isinstance(at_vi, bool) or not 1 <= at_vi <= MAX_VI:
        raise NetworkError(f"`at_vi` must be an integer between 1 and {MAX_VI}.")
    hold, settle = int(hold), int(settle)
    if not 1 <= hold <= 120 or not 0 <= settle <= 300:
        raise NetworkError("`hold` must be 1..120 VIs and `settle` 0..300 VIs.")
    tokens = [t.strip().upper() for t in str(button or "").split("+") if t.strip()]
    if not tokens:
        raise NetworkError("Name the button(s) to press, e.g. `A` or `A+SX=60`.")
    for tok in tokens:
        if tok not in VALID_BUTTONS and not _STICK_RE.match(tok):
            raise NetworkError(f"Unknown button `{tok}`. Valid buttons: {', '.join(sorted(VALID_BUTTONS))}, SX=<n>, SY=<n>.")
    use_dev_boot = bool(read(net, slug, playthrough_id).get("dev_boot"))
    cache: list = []

    def runner_factory():
        if not cache:
            cache.append(_pick_runner(net, slug, target, expansion_pak=expansion_pak, use_dev_boot=use_dev_boot, run=run, log=log))
        return cache[0]

    norm, resolved, _ = _prepare(net, slug, inputs, runner_factory, big_endian, playthrough_id=playthrough_id)
    runner = runner_factory()
    prefix = [e for e in norm.split(",") if e and int(e.split(":", 1)[0]) < at_vi]
    sample = min(MAX_VI, at_vi + hold + settle)
    base = runner(",".join(prefix), [sample]).get(sample)
    probe = runner(",".join([*prefix, f"{at_vi}:{'+'.join(tokens)}", f"{at_vi + hold}:"]), [sample]).get(sample)
    if not base or not probe:
        raise NetworkError(f"The {target} run did not produce a RAM dump at VI {sample}.")

    changed: list[int] = []
    capped = False
    for off in range(0, min(len(base), len(probe)), PAGE):
        if base[off:off + PAGE] == probe[off:off + PAGE]:
            continue
        for w in range(off, min(off + PAGE, len(base), len(probe)) - 3, 4):
            if base[w:w + 4] != probe[w:w + 4]:
                changed.append(w)
        if len(changed) >= 20_000:
            capped = True
            break
    endian = ">" if big_endian else "<"
    starts, rows = _symbol_index(net, slug)
    named: dict[str, dict] = {}
    unnamed: list[int] = []
    for w in changed:
        i = bisect.bisect_right(starts, w) - 1
        row = rows[i] if i >= 0 else None
        if row is not None and w < starts[i] + max(int(row["size"] or 0), 4):
            entry = named.setdefault(row["name"], {"polished": bool(row["polished"]), "words": []})
            entry["words"].append(w)
        else:
            unnamed.append(w)
    lines = [
        f"Pressed `{'+'.join(tokens)}` at VI {at_vi} for {hold} VIs on `{target}`; compared RAM at VI {sample} "
        f"against the same run without it: {len(changed)}{'+' if capped else ''} word(s) differ."
    ]
    if resolved:
        lines.append("Conditional script resolved: " + "; ".join(resolved) + ".")
    ordered = sorted(named.items(), key=lambda kv: (not kv[1]["polished"], kv[1]["words"][0]))
    if ordered:
        lines.append("\nNamed globals that changed (old → new, first changed word):")
        for name, info in ordered[:limit]:
            w = info["words"][0]
            old = struct.unpack_from(endian + "i", base, w)[0]
            new = struct.unpack_from(endian + "i", probe, w)[0]
            tag = "" if info["polished"] else " (not polished)"
            more = f", {len(info['words'])} words" if len(info["words"]) > 1 else ""
            lines.append(f"- `{name}` @0x{0x80000000 | w:08X}: {old} → {new}{tag}{more}")
        if len(ordered) > limit:
            lines.append(f"- … and {len(ordered) - limit} more named globals.")
    if unnamed:
        clusters: list[list[int]] = []
        for w in unnamed:
            if clusters and w - clusters[-1][-1] <= 16:
                clusters[-1].append(w)
            else:
                clusters.append([w])
        lines.append(f"\n{len(unnamed)} changed word(s) have no symbol, in {len(clusters)} cluster(s); the biggest:")
        for c in sorted(clusters, key=len, reverse=True)[:8]:
            w = c[0]
            old = struct.unpack_from(endian + "i", base, w)[0]
            new = struct.unpack_from(endian + "i", probe, w)[0]
            lines.append(f"- 0x{0x80000000 | w:08X}..0x{0x80000000 | c[-1]:08X} ({len(c)} words): first {old} → {new}")
    if not changed:
        lines.append("\nNothing changed: the game ignored that input at that moment (or it was waiting on a timer).")
    return {"changed": len(changed), "named": {k: v["words"] for k, v in named.items()}, "unnamed": unnamed[:200],
            "text": "\n".join(lines)}


def capture_frames(
    net,
    slug: str,
    inputs: str = "",
    count: int = 4,
    interval: float = 2.0,
    cols: int = 2,
    from_vi: int = 0,
    *,
    playthrough_id: str = DEFAULT_ID,
    capture_fn=None,
    log=print,
) -> dict:
    """Capture a contact sheet PNG of frames from the port running `inputs`, optionally starting at `from_vi`."""
    from . import screenshot_sheet

    if not isinstance(from_vi, int) or isinstance(from_vi, bool) or from_vi < 0 or from_vi > MAX_VI:
        raise NetworkError(f"`from_vi` must be an integer between 0 and {MAX_VI}.")
    with net.progress.view():
        proj = _project(net, slug)
    saved = read(net, slug, playthrough_id)
    use_dev_boot = bool(saved.get("dev_boot"))
    raw_inputs = expand_saved_prefix(net, slug, inputs, playthrough_id=playthrough_id) if str(inputs or "").strip() else saved["inputs"]
    script = _normalize_inputs(raw_inputs) if raw_inputs else ""
    from_seconds = round(from_vi / 60.0, 2) if from_vi else 0.0
    runner = capture_fn or screenshot_sheet.capture
    kwargs = {"count": count, "interval": interval, "cols": cols, "inputs": script, "log": log}
    if from_seconds > 0:
        kwargs["from_seconds"] = from_seconds
    if use_dev_boot:
        kwargs["dev_boot"] = True
    result = runner(net, slug, **kwargs)
    png_path = screenshot_sheet.sheet_path(Path(proj["root"]))
    path_str = str(png_path) if png_path else str(screenshot_sheet.folder(Path(proj["root"])) / "sheet.png")
    tiles = result.get("tiles", count)
    width = result.get("width", 0)
    height = result.get("height", 0)
    skip = max(0, math.floor(from_seconds / float(interval))) if from_seconds > 0 else 0
    tile_labels = ", ".join(
        f"tile {i + 1} ≈ VI {round((skip + i + 1) * float(interval) * 60)} ({(skip + i + 1) * float(interval):.1f}s)"
        for i in range(tiles)
    )
    text = (
        f"Captured {tiles} frame(s) ({result.get('cols', cols)}×{result.get('rows', 1)}, {width}×{height}px) "
        f"every {interval}s" + (f" starting after VI {from_vi}" if from_vi else "") + f" into `{path_str}`.\n"
        f"Frames (left-to-right, top-to-bottom): {tile_labels}.\n"
        "The contact sheet PNG is attached inline."
    )
    if script:
        last_vi = max((int(part.split(":", 1)[0]) for part in script.split(",") if ":" in part), default=0)
        covered_vi = round((skip + tiles) * float(interval) * 60)
        if last_vi > covered_vi:
            text += (
                f"\nNote: your script has inputs up to VI {last_vi} (~{last_vi / 60:.1f}s), which is after the last "
                f"captured frame (~{covered_vi / 60:.1f}s); pass `from_vi` or increase `interval`/`count` to see frames after those inputs."
            )
    return {**result, "path": path_str, "text": text}
