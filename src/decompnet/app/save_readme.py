"""The changing parts of a saved project's README, without replacing the owner's notes.

HTML comments mark the text we own. The local SVG travels with the save and needs no image service or game data.
"""

import json
import math
import re
import threading
import time
from collections import Counter
from html import escape

from ..network import IN_BUILD, SET_ASIDE, NetworkError

CARD = "decompdecomp-progress.svg"
GRID_CARD = "decompdecomp-function-map.svg"
CARDS = (CARD, GRID_CARD)
MAP_COLUMNS = 80
MAX_TILES = 4800
SVG_WIDTH = 880
TREEMAP_HEIGHT = 480
COLORS = {
    "matched": "#3fb950",
    "partial": "#238636",
    "attempt": "#d29922",
    "open": "#21262d",
    "aside": "#6e3630",
}
GRID_COLORS = {"matched": "#238636", "attempt": "#bf8700", "open": "#64748b", "aside": "#b54747"}


def block(name, content, newline="\n"):
    return f"<!-- decompdecomp:{name}:start -->\n{content}\n<!-- decompdecomp:{name}:end -->".replace("\n", newline)


def _replace(text, name, content):
    newline = "\r\n" if "\r\n" in text else "\n"
    start, end = f"<!-- decompdecomp:{name}:start -->", f"<!-- decompdecomp:{name}:end -->"
    # Incomplete or duplicated markers may surround someone's notes. Leave those alone.
    if text.count(start) == text.count(end) == 1 and text.index(start) < text.index(end):
        before, rest = text.split(start, 1)
        _, after = rest.split(end, 1)
        return before + block(name, content, newline) + after
    if start in text or end in text:
        return text
    return text + (newline if text.endswith("\n") else newline * 2) + block(name, content, newline) + newline


def update(net, proj, folder, initial, best, details=None):
    """Refresh counts and graphics in both save modes; create the guide only on the first save."""
    store = net.project_store(proj['id'])
    # One snapshot, bounded packets: sqlite3 hands the GIL back for every
    # returned row. Thousands of metadata rows can stall a save behind CPU-heavy
    # background workers even though no source payloads are read here.
    packets = store.all(f"""WITH numbered AS (
        SELECT name, CASE WHEN {SET_ASIDE} THEN 'aside'
            WHEN status='matched' THEN 'matched'
            WHEN best_score IS NOT NULL THEN 'attempt' ELSE 'open' END AS state,
            COALESCE(unit, '') AS unit,
            COALESCE(size, 0) AS size,
            row_number() OVER (ORDER BY vram, unit, name) AS ordinal
        FROM functions WHERE project_id=? AND {IN_BUILD})
        SELECT json_group_array(json_array(ordinal,name,state,unit,size)) AS packet
        FROM numbered GROUP BY (ordinal-1)/128 ORDER BY min(ordinal)""", proj['id'])
    ordered = []
    while packets:
        ordered.extend(json.loads(packets.pop()['packet']))
    # Aggregate input ordering is not guaranteed; ordinals retain the original
    # address/unit/name order, including SQLite's NULL-first ordering.
    ordered.sort(key=lambda row: row[0])
    states = [(name, state, unit, size) for _, name, state, unit, size in ordered]
    cfg = net.cfg(proj)
    progress, svg, grid_svg = progress_cards(states, best, cfg.get("platform") or "", title=proj["name"] or "")
    path = folder / "README.md"
    image = folder / CARD
    grid_image = folder / GRID_CARD
    for target in (path, image, grid_image):
        # A save, a sync or an autosave writes these; a link here would write outside the progress folder.
        if target.is_symlink():
            raise NetworkError("Progress paths cannot use symbolic links. Replace the link and try again.")
        if target.exists() and target.is_dir():
            raise NetworkError("The save folder contains a path with the wrong type. Move it and try again.")
    # Preserve CRLF, Unicode, and every byte outside our blocks when adopting an existing README.
    text = path.read_bytes().decode("utf-8") if path.exists() else initial
    newline = "\r\n" if "\r\n" in text else "\n"
    if "<!-- decompdecomp:progress:" not in text:
        # Older saves and hand-written guides can contain this one known counter line. Adopt only a full
        # numeric line, never a paragraph or a line with someone's extra notes on it.
        legacy = r"(?m)^- \*\*Progress:\*\* [\d,]+ matching function(?:s|\(s\))?[,;] [\d,]+ best attempt(?:s|\(s\))?(?=\r?$)"
        text = re.sub(legacy, lambda _: block("progress", progress, newline), text, count=1)
    if details is not None and "<!-- decompdecomp:details:start -->" in text:
        text = _replace(text, "details", details)
    text = _replace(text, "progress", progress)
    visuals = (f"## Progress map\n\n![Decompilation completion treemap]({CARD})\n\n"
               f"![Decompilation completion and function map]({GRID_CARD})\n\n"
               "Green: matched. Gold: attempted. Grey: open. Red: set aside. "
               "Functions follow address, then source unit and name order.\n"
               "The images and tagged counts update on save. Keep project notes outside the hidden "
               "`decompdecomp` comment pairs to preserve them.")
    text = _replace(text, "visuals", visuals)
    encoded = text.encode("utf-8")
    if not path.exists() or path.read_bytes() != encoded:
        path.write_bytes(encoded)
    if not image.exists() or image.read_text(encoding="utf-8") != svg:
        image.write_text(svg, encoding="utf-8")
    if not grid_image.exists() or grid_image.read_text(encoding="utf-8") != grid_svg:
        grid_image.write_text(grid_svg, encoding="utf-8")
    if details is None:
        cfg = net.cfg(proj)
        compiler = cfg.get("compiler") or {}
        compiler = compiler.get("toolchain") if isinstance(compiler, dict) else str(compiler)
        details = (f"- **Game:** {proj['name']}\n- **Platform:** {cfg.get('platform') or 'not recorded'}\n"
                   f"- **Compiler:** {compiler or 'not recorded'}")
    _update_root(folder, details, progress, _port_progress(net, proj, folder))


def _update_root(folder, details, progress, port=None):
    """In a rebuildable repository the progress folder is a subfolder, and visitors land on the root README: carry
    the game, platform, compiler, counts and progress map there too (the picture is the progress folder's own)."""
    root = folder.parent
    if folder.name != "progress" or not (root / "build.json").is_file():
        return
    path = root / "README.md"
    if path.is_symlink() or path.is_dir() or not path.is_file():
        return
    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    visuals = (f"![Decompilation completion treemap](progress/{CARD})\n\n"
               f"![Decompilation completion and function map](progress/{GRID_CARD})\n\n"
               "Green: matched. Gold: attempted. Grey: open. Red: set aside.")
    blocks = [(name, content) for name, content in (("details", details), ("progress", progress), ("visuals", visuals),
                                                    ("port", port)) if content is not None]
    if "<!-- decompdecomp:visuals:start -->" in text:
        for name, content in blocks:
            if name == "port" and "<!-- decompdecomp:port:start -->" not in text:
                # Repositories saved before this section existed: add it right after the progress map.
                text = text.replace("<!-- decompdecomp:visuals:end -->",
                                    "<!-- decompdecomp:visuals:end -->" + newline * 2 + block(name, content, newline), 1)
            else:
                text = _replace(text, name, content)
    else:
        # First time: put the summary under the title, before the build instructions, instead of at the very end.
        summary = newline.join(block(name, content, newline) for name, content in blocks)
        head, sep, rest = text.partition(newline)
        if head.startswith("# "):
            text = head + sep + newline + summary + newline + (rest if rest.startswith(newline) else newline + rest)
        else:
            text = summary + newline + newline + text
    if (root / "requirements.txt").is_file():  # (its build became standalone after its export: build_tools.py)
        from ..rom.export import BUILD_STEPS, OLD_BUILD_STEP
        text = text.replace(OLD_BUILD_STEP, BUILD_STEPS.replace("\n", newline))
    encoded = text.encode("utf-8")
    if path.read_bytes() != encoded:
        path.write_bytes(encoded)


def progress_cards(states, best, platform, title=""):
    """Render the generated README counters, treemap SVG, and classic function-grid SVG."""
    counts = Counter(row[1] for row in states)
    total = len(states) - counts["aside"]
    pct = 100 * counts["matched"] / total if total else 0
    progress = (f"- **Progress:** {counts['matched']} matching function(s), {best} best attempt(s)\n"
                f"- **Completion:** {counts['matched']:,} / {total:,} functions ({pct:.1f}%). "
                f"{counts['aside']:,} set aside, excluded from completion.")
    return (progress, _card(states, counts, total, pct, platform, title=title),
            _grid_card(states, counts, total, pct, platform))


def progress_content(states, best, platform, title=""):
    """Render the generated README counters and treemap SVG from an ordered function map."""
    progress, svg, _ = progress_cards(states, best, platform, title=title)
    return progress, svg


def _grid_card(states, counts, total, pct, platform=""):
    """Classic 80-column per-function box grid; mixed tiles show each state's actual fraction."""
    group_size = max(1, math.ceil(len(states) / MAX_TILES))
    tiles = math.ceil(len(states) / group_size)
    height = 180 + math.ceil(tiles / MAP_COLUMNS) * 10
    label = f"{counts['matched']:,} / {total:,} functions matched ({pct:.1f}%)"
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="840" height="{height}" '
           f'viewBox="0 0 840 {height}" role="img" aria-labelledby="title desc">',
           f'<title id="title">{label}</title>',
           '<desc id="desc">Completion excludes set-aside functions. Green: matched; gold: attempted; '
           'grey: open; red: set aside.</desc>',
           f'<rect width="840" height="{height}" rx="12" fill="#0f172a"/>',
           '<g font-family="sans-serif" fill="#f1f5f9">',
           '<text x="20" y="32" font-size="20">Decompilation progress</text>',
           f'<text x="820" y="32" text-anchor="end" font-size="16">{escape(platform)}</text>',
           f'<text x="20" y="59" font-size="16">{label}</text>',
           '<rect x="20" y="74" width="800" height="18" rx="4" fill="#334155"/>',
           f'<rect x="20" y="74" width="{8 * pct:.3f}" height="18" rx="4" fill="{GRID_COLORS["matched"]}"/>']
    for index, (state, color) in enumerate(GRID_COLORS.items()):
        x = 20 + index * 200
        svg.extend([f'<rect x="{x}" y="108" width="10" height="10" fill="{color}"/>',
                    f'<text x="{x + 16}" y="118" font-size="13">{state.title()}: {counts[state]:,}</text>'])
    svg.append(f'<text x="20" y="144" font-size="12">Function map: up to {group_size:,} function(s) per tile</text>')
    for index, offset in enumerate(range(0, len(states), group_size)):
        group = states[offset:offset + group_size]
        parts = Counter(row[1] for row in group)
        title = group[0][0] if len(group) == 1 else f"Functions {offset + 1:,}–{offset + len(group):,}"
        svg.append(f'<g><title>{escape(title)}: {escape(str(dict(parts)))}</title>')
        x, y = 20 + (index % MAP_COLUMNS) * 10, 160 + (index // MAP_COLUMNS) * 10
        for state, color in GRID_COLORS.items():
            width = 8 * parts[state] / len(group)
            if width:
                svg.append(f'<rect x="{x:.3f}" y="{y}" width="{width:.3f}" height="8" fill="{color}"/>')
                x += width
        svg.append('</g>')
    return "\n".join(svg + ['</g></svg>', ''])


def _format_bytes(n):
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n:,} B"


def _squarify(items, x, y, w, h):
    """Bruls-Huizing-van Wijk squarified treemap layout. Returns list of (rx, ry, rw, rh, item)."""
    if not items or w <= 0 or h <= 0:
        return []
    total = sum(weight for weight, _ in items)
    if total <= 0:
        return []
    scale = (w * h) / total
    areas = [(weight * scale, item) for weight, item in items if weight > 0]
    rects = []
    rx, ry, rw, rh = float(x), float(y), float(w), float(h)
    idx = 0
    n = len(areas)

    def _worst(row_areas, side):
        if not row_areas or side <= 0:
            return float("inf")
        s = sum(row_areas)
        s2 = s * s
        side2 = side * side
        return max(max((side2 * a) / s2, s2 / (side2 * a)) for a in row_areas)

    while idx < n and rw > 0 and rh > 0:
        side = min(rw, rh)
        row = [areas[idx]]
        row_areas = [areas[idx][0]]
        idx += 1
        while idx < n:
            cand = areas[idx][0]
            if _worst(row_areas + [cand], side) <= _worst(row_areas, side):
                row.append(areas[idx])
                row_areas.append(cand)
                idx += 1
            else:
                break
        row_sum = sum(row_areas)
        if rw >= rh:
            col_w = row_sum / rh if rh > 0 else 0
            cy = ry
            for area, item in row:
                ch = area / col_w if col_w > 0 else 0
                rects.append((rx, cy, col_w, ch, item))
                cy += ch
            rx += col_w
            rw = max(0.0, rw - col_w)
        else:
            row_h = row_sum / rw if rw > 0 else 0
            cx = rx
            for area, item in row:
                cw = area / row_h if row_h > 0 else 0
                rects.append((cx, ry, cw, row_h, item))
                cx += cw
            ry += row_h
            rh = max(0.0, rh - row_h)
    return rects


def _tile_style(matched, attempt, open_cnt, aside):
    non_aside = matched + attempt + open_cnt
    if non_aside == 0:
        return COLORS["aside"], "#f0c4bf"
    if matched == non_aside:
        return COLORS["matched"], "#0d1117"
    if matched > 0:
        return (COLORS["partial"], "#e6edf3") if matched * 2 >= non_aside else (COLORS["attempt"], "#0d1117")
    if attempt > 0:
        return COLORS["attempt"], "#0d1117"
    return COLORS["open"], "#8b949e"


def _fit_label(label, w, h):
    if h < 16 or w < 30 or not label:
        return None
    for size in (13, 11, 10):
        if h >= size + 5 and len(label) * (size * 0.62) + 8 <= w:
            return size, label
    return None


def _normalize_states(states):
    normalized = []
    for row in states:
        if len(row) >= 4:
            normalized.append((row[0], row[1], row[2] or "", int(row[3] or 0)))
        else:
            normalized.append((row[0], row[1], "", 0))
    return normalized


def _unit_label(unit):
    leaf = unit.rsplit("/", 1)[-1]
    for ext in (".cpp", ".cxx", ".cc", ".c", ".s", ".asm"):
        if leaf.endswith(ext) and len(leaf) > len(ext):
            return leaf[:-len(ext)]
    return leaf


def _build_treemap_groups(rows):
    """Group functions into directory -> unit tiles when units are present, else bounded function tiles."""
    has_units = any(unit for _, _, unit, _ in rows)
    use_bytes = any(size > 0 for _, _, _, size in rows)
    if has_units:
        units = {}
        for name, state, unit, size in rows:
            key = unit or "(unassigned)"
            entry = units.setdefault(key, {"unit": key, "matched": 0, "attempt": 0, "open": 0, "aside": 0,
                                           "bytes": 0, "matched_bytes": 0})
            entry[state] += 1
            entry["bytes"] += size
            if state == "matched":
                entry["matched_bytes"] += size
        groups = {}
        for key, info in units.items():
            folder = key.rsplit("/", 1)[0] if "/" in key else "src"
            groups.setdefault(folder, []).append(info)
        result = []
        for folder, ulist in groups.items():
            tiles = []
            for info in ulist:
                non_aside = info["matched"] + info["attempt"] + info["open"]
                weight = info["bytes"] if use_bytes and info["bytes"] > 0 else max(1, non_aside + info["aside"])
                tile_pct = 100 * info["matched"] / non_aside if non_aside else 0.0
                tip = f"{info['unit']}\n"
                if use_bytes and info["bytes"] > 0:
                    tip += f"{_format_bytes(info['bytes'])} code, {tile_pct:.1f}% matched\n"
                tip += f"{info['matched']:,} of {non_aside:,} functions matched"
                if info["attempt"]:
                    tip += f", {info['attempt']:,} attempted"
                if info["aside"]:
                    tip += f", {info['aside']:,} set aside"
                color, text_color = _tile_style(info["matched"], info["attempt"], info["open"], info["aside"])
                tiles.append((weight, {"label": _unit_label(info["unit"]), "tip": tip,
                                       "color": color, "text_color": text_color}))
            tiles.sort(key=lambda t: (-t[0], t[1]["label"]))
            group_bytes = sum(i["bytes"] for i in ulist)
            group_funcs = sum(i["matched"] + i["attempt"] + i["open"] + i["aside"] for i in ulist)
            group_weight = sum(w for w, _ in tiles)
            header = f"{folder} · {_format_bytes(group_bytes)}" if use_bytes and group_bytes > 0 else f"{folder} · {group_funcs:,} funcs"
            result.append((group_weight, {"header": header, "tiles": tiles}))
        result.sort(key=lambda g: (-g[0], g[1]["header"]))
        return result, 1

    group_size = max(1, math.ceil(len(rows) / MAX_TILES))
    tiles = []
    for offset in range(0, len(rows), group_size):
        chunk = rows[offset:offset + group_size]
        parts = Counter(state for _, state, _, _ in chunk)
        chunk_bytes = sum(size for _, _, _, size in chunk)
        weight = chunk_bytes if use_bytes and chunk_bytes > 0 else len(chunk)
        title = chunk[0][0] if len(chunk) == 1 else f"Functions {offset + 1:,}–{offset + len(chunk):,}"
        tip = f"{title}: {dict(parts)}"
        color, text_color = _tile_style(parts["matched"], parts["attempt"], parts["open"], parts["aside"])
        tiles.append((weight, {"label": chunk[0][0] if len(chunk) == 1 else "", "tip": tip,
                               "color": color, "text_color": text_color}))
    return [(sum(w for w, _ in tiles), {"header": "", "tiles": tiles})], group_size


def _card(states, counts, total, pct, platform="", title=""):
    """Render a GitHub-dark squarified treemap progress SVG."""
    rows = _normalize_states(states)
    total_bytes = sum(size for _, state, _, size in rows if state != "aside")
    matched_bytes = sum(size for _, state, _, size in rows if state == "matched")
    heading = title or "Decompilation progress"
    subtitle = f"{platform} · code matched byte for byte" if platform else "code matched byte for byte"
    label = f"{counts['matched']:,} / {total:,} functions matched ({pct:.1f}%)"
    stats_line = (f"{counts['matched']:,} / {total:,} functions · {matched_bytes:,} / {total_bytes:,} bytes"
                  if total_bytes > 0 else label)
    pct_text = f"{pct:.0f}%" if pct in (0, 100) else f"{pct:.1f}%"
    pct_color = COLORS["matched"] if pct >= 100 and total > 0 else "#e6edf3"
    bar_w = SVG_WIDTH - 24
    matched_w = bar_w * (counts["matched"] / total) if total else 0.0
    attempted_w = bar_w * ((counts["matched"] + counts["attempt"]) / total) if total else 0.0

    groups, group_size = _build_treemap_groups(rows) if rows else ([], 1)
    map_top = 122
    map_h = TREEMAP_HEIGHT if rows else 48
    height = map_top + map_h + 14

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SVG_WIDTH} {height}" '
        f'width="{SVG_WIDTH}" height="{height}" '
        f'font-family="\'Segoe UI\', \'Helvetica Neue\', Helvetica, Arial, sans-serif" '
        f'role="img" aria-labelledby="title desc">',
        f'<title id="title">{escape(label)}</title>',
        '<desc id="desc">Completion excludes set-aside functions. Green: matched; gold: attempted; '
        'dark: open; red: set aside.</desc>',
        f'<rect width="{SVG_WIDTH}" height="{height}" fill="#0d1117"/>',
        f'<text x="18" y="42" font-size="26" font-weight="600" fill="#e6edf3">{escape(heading)}</text>',
        f'<text x="18" y="66" font-size="13" fill="#8b949e">{escape(subtitle)}</text>',
        f'<text x="{SVG_WIDTH - 18}" y="48" font-size="36" font-weight="700" text-anchor="end" '
        f'fill="{pct_color}">{pct_text}</text>',
        f'<text x="{SVG_WIDTH - 18}" y="66" font-size="13" fill="#8b949e" text-anchor="end">{escape(stats_line)}</text>',
        f'<rect x="12" y="80" width="{bar_w}" height="6" rx="3" fill="#161b22"/>',
    ]
    if attempted_w > 0:
        svg.append(f'<rect x="12" y="80" width="{attempted_w:.2f}" height="6" rx="3" fill="{COLORS["attempt"]}"/>')
    if matched_w > 0:
        svg.append(f'<rect x="12" y="80" width="{matched_w:.2f}" height="6" rx="3" fill="{COLORS["matched"]}"/>')

    legend = [("Matched", COLORS["matched"], counts["matched"]),
              ("Attempted", COLORS["attempt"], counts["attempt"]),
              ("Open", COLORS["open"], counts["open"]),
              ("Set aside", COLORS["aside"], counts["aside"])]
    lx = 18
    for name, color, count in legend:
        svg.append(f'<rect x="{lx}" y="98" width="10" height="10" rx="2" fill="{color}" stroke="#30363d" stroke-width="0.5"/>')
        svg.append(f'<text x="{lx + 15}" y="107" font-size="12" fill="#8b949e">{name}: {count:,}</text>')
        lx += 145
    if group_size > 1:
        svg.append(f'<text x="{SVG_WIDTH - 18}" y="107" font-size="11" fill="#8b949e" text-anchor="end">'
                   f'Up to {group_size:,} function(s) per tile</text>')

    svg.append('<g>')
    if not rows:
        svg.append(f'<rect x="12" y="{map_top}" width="{bar_w}" height="{map_h}" rx="4" fill="#161b22"/>')
        svg.append(f'<text x="{SVG_WIDTH // 2}" y="{map_top + 29}" font-size="13" fill="#8b949e" '
                   f'text-anchor="middle">No functions recorded yet</text>')
    else:
        for gx, gy, gw, gh, group in _squarify(groups, 12, map_top, bar_w, map_h):
            pad = 2.0
            bx, by, bw, bh = gx + pad, gy + pad, max(0.0, gw - pad * 2), max(0.0, gh - pad * 2)
            if bw <= 0 or bh <= 0:
                continue
            has_header = bool(group["header"]) and bh >= 32 and bw >= 60
            header_h = 18.0 if has_header else 0.0
            svg.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="#161b22"/>')
            if has_header:
                max_chars = max(4, int((bw - 10) / 6.8))
                hdr = group["header"] if len(group["header"]) <= max_chars else group["header"][:max_chars - 1] + "…"
                svg.append(f'<text x="{bx + 5:.1f}" y="{by + 13:.1f}" font-size="11" font-weight="600" '
                           f'fill="#e6edf3">{escape(hdr)}</text>')
            inner_x, inner_y = bx + 1.0, by + header_h + 1.0
            inner_w, inner_h = max(0.0, bw - 2.0), max(0.0, bh - header_h - 2.0)
            for tx, ty, tw, th, tile in _squarify(group["tiles"], inner_x, inner_y, inner_w, inner_h):
                if tw <= 0.2 or th <= 0.2:
                    continue
                svg.append(f'<g><title>{escape(tile["tip"])}</title>'
                           f'<rect x="{tx:.1f}" y="{ty:.1f}" width="{tw:.1f}" height="{th:.1f}" '
                           f'fill="{tile["color"]}" stroke="#161b22" stroke-width="1"/>')
                fitted = _fit_label(tile["label"], tw, th)
                if fitted:
                    fsize, flabel = fitted
                    svg.append(f'<text x="{tx + 3:.1f}" y="{ty + fsize + 2:.1f}" font-size="{fsize}" '
                               f'fill="{tile["text_color"]}" pointer-events="none">{escape(flabel)}</text>')
                svg.append('</g>')
    svg.append('</g></svg>')
    return "\n".join(svg) + "\n"


# The README's porting section, made on its own thread: {(id(net), slug): (made at, text or None)}
_port_texts: dict = {}
_port_making: set = set()
_port_guard = threading.Lock()
# How long a porting section is shown before it is made again
PORT_REFRESH_SECONDS = 300


def _start(work):
    threading.Thread(target=work, name="readme-port", daemon=True).start()


def _port_progress(net, proj, folder):
    """The porting section a save writes now: the last one made, and a new one started on its own thread when that
    is missing or old (the next save writes it). None (the README keeps the section it has) until one is made.

    A save writes the README under the project's lock, and the checklist identifies the game's SDK functions and
    reads the last PC compile, link and asset map: it held a game's lock for 80 s while its helpers waited."""
    if folder.name != "progress" or not (folder.parent / "build.json").is_file():
        return None
    key = (id(net), proj["slug"])
    with _port_guard:
        made = _port_texts.get(key)
        due = (made is None or time.monotonic() - made[0] >= PORT_REFRESH_SECONDS) and key not in _port_making
        if due:
            _port_making.add(key)

    def work():
        text = None
        try:
            text = _port_text(net, proj, folder)
        finally:
            with _port_guard:
                _port_making.discard(key)
                if len(_port_texts) >= 256:
                    _port_texts.clear()
                _port_texts[key] = (time.monotonic(), text)
    if due:
        _start(work)
    with _port_guard:
        made = _port_texts.get(key)
    return made[1] if made else None


def _port_text(net, proj, folder):
    """The Porting tab's checklist as README text, so visitors see how far a native build of the game is. None when the
    report can't be read (a save must never fail on it)."""
    try:
        from ..port.readiness import STEPS, checklist, steps_done
        report = checklist(net, proj["slug"])
        done = steps_done(report)
    except Exception:  # noqa: BLE001 - a README refresh is never a reason to lose a save
        return None
    pc, link, assets = report.get("pc"), report.get("link"), report.get("assets")
    detail = {"code": f"{report['code']['c']:,} of {report['code']['total']:,} functions in C",
              "compiles": f"{pc['ok'] + pc['warned']:,} of {pc['total']:,} functions compile" if pc else "not checked yet",
              "links": f"{link['undefined']:,} symbols still undefined" if link else "not checked yet",
              "assets": (f"{assets['resources']:,} resources mapped" if assets else "not checked yet")}
    lines = ["## Porting progress", "",
             "A native build of the game (Windows, Linux, macOS) needs these steps. The game's own data is never in this "
             "repository: each person's port is built from their own copy.", "", "| Step | Status | Detail |", "| :-- | :-- | :-- |"]
    lines += [f"| {title} | {'✅ done' if step in done else '⬜ in progress'} | {detail[step]} |"
              for step, title in STEPS.items()]
    runtimes = report.get("runtimes") or []
    if runtimes:
        lines += ["", "**Runtimes:** " + "; ".join(
            f"{r['name']}: " + ("ready to play" if r["playable"] else "needs " + ", ".join(r["missing"][:3]).lower() if r["missing"]
                                else "not built yet") for r in runtimes)]
    return "\n".join(lines)
