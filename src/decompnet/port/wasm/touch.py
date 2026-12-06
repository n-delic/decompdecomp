"""On-screen touch controls for every touchscreen export (Android, iPhone / iPad, web, and future touchscreen devices;
docs/PORTING.md, "Touch controls"): the layout the Porting tab's editor makes (js/touch.js), kept in the project
database, and its exported forms:
- `pack(layout)`: the binary blob (`DDT1`) for native hosts (Android's `libtouch.so`, read by `android/glue.c`);
- `for_web(layout)`: the self-contained JSON (`touch.json`, with each control's PNG) for web, iOS and any future
  WebView target (read by `web/touch.js`).

A layout: {"version": 1, "enabled", "hide_with_gamepad", "controls": [control, ...]}. A control:
- "kind": "button" (presses `mask`, N64 buttons), "stick" (the analog stick, from where the finger is), or "dpad"
  (four ways: the d-pad's buttons, or the stick pushed all the way, `output`);
- "x", "y": its centre, as fractions of the screen's width and height; "w", "h": its size, in screen heights, so a
  round button stays round on any screen;
- "shape", "color", "label": a built-in look (`SHAPES`), drawn by the editor; or "image": the user's own picture (a
  PNG data URL); "image_png" is the look as the editor last drew it, what the export shows;
- "opacity", "opacity_pressed": 0-100, how solid it is untouched and pressed.
"""

from __future__ import annotations

import base64
import json
import math
import re
import struct
import zlib

from ...network import NetworkError

BUTTONS = {"A": 0x8000, "B": 0x4000, "Z": 0x2000, "START": 0x1000, "D-UP": 0x0800, "D-DOWN": 0x0400,
           "D-LEFT": 0x0200, "D-RIGHT": 0x0100, "L": 0x0020, "R": 0x0010, "C-UP": 0x0008, "C-DOWN": 0x0004,
           "C-LEFT": 0x0002, "C-RIGHT": 0x0001}
KINDS = ("button", "stick", "dpad")
SHAPES = ("circle", "rounded", "pedal", "stick", "dpad")
EXPORT_KINDS = ("android", "ios", "web")  # every touchscreen-capable export consumes this layout
MAX_CONTROLS, MAX_IMAGE = 40, 256
KEY = "port-touch-controls:{}"


def _control(kind, label, x, y, w, h, mask=0, shape="circle", color="#3a7bd5", output="dpad"):
    ids = {"^": "up", "v": "down", "<": "left", ">": "right"}
    return {"id": "".join(ids.get(ch, ch) for ch in label.lower()) or kind, "kind": kind, "label": label, "x": x, "y": y, "w": w,
            "h": h, "mask": mask, "output": output, "shape": shape, "color": color, "image": "", "image_png": "",
            "opacity": 45, "opacity_pressed": 85}


def default_layout() -> dict:
    """Thumbs on either side of a 4:3 picture: the stick and Z on the left, A, B and the C buttons on the right."""
    b = BUTTONS
    return {"version": 1, "enabled": True, "hide_with_gamepad": True, "controls": [
        _control("stick", "", 0.11, 0.70, 0.36, 0.36, shape="stick", color="#888888"),
        _control("button", "Z", 0.07, 0.36, 0.16, 0.16, b["Z"], "rounded", "#777777"),
        _control("button", "L", 0.07, 0.12, 0.18, 0.11, b["L"], "rounded", "#777777"),
        _control("button", "R", 0.93, 0.12, 0.18, 0.11, b["R"], "rounded", "#777777"),
        _control("button", "A", 0.92, 0.74, 0.19, 0.19, b["A"], "circle", "#3a7bd5"),
        _control("button", "B", 0.83, 0.88, 0.17, 0.17, b["B"], "circle", "#2e9e4f"),
        _control("button", "C^", 0.88, 0.34, 0.10, 0.10, b["C-UP"], "circle", "#d9b700"),
        _control("button", "Cv", 0.88, 0.54, 0.10, 0.10, b["C-DOWN"], "circle", "#d9b700"),
        _control("button", "C<", 0.84, 0.44, 0.10, 0.10, b["C-LEFT"], "circle", "#d9b700"),
        _control("button", "C>", 0.92, 0.44, 0.10, 0.10, b["C-RIGHT"], "circle", "#d9b700"),
        _control("button", "START", 0.5, 0.93, 0.16, 0.08, b["START"], "rounded", "#aa3333"),
    ]}


def _num(value, low, high, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(v) else min(high, max(low, v))


def _data_url(value) -> str:
    text = str(value or "")
    return text if re.fullmatch(r"data:image/png;base64,[A-Za-z0-9+/=]{1,1400000}", text) else ""


def normalize(layout) -> dict:
    """A layout as saved: every field checked and clamped, unknown ones dropped."""
    if not isinstance(layout, dict) or not isinstance(layout.get("controls"), list):
        raise NetworkError("a touch layout needs a list of controls")
    if len(layout["controls"]) > MAX_CONTROLS:
        raise NetworkError(f"a touch layout has at most {MAX_CONTROLS} controls")
    controls = []
    for i, c in enumerate(layout["controls"]):
        if not isinstance(c, dict):
            raise NetworkError("each touch control is an object")
        kind = c.get("kind") if c.get("kind") in KINDS else "button"
        color = str(c.get("color") or "")
        controls.append({
            "id": re.sub(r"[^A-Za-z0-9_-]", "", str(c.get("id") or ""))[:40] or f"control-{i}",
            "kind": kind, "label": str(c.get("label") or "")[:12],
            "x": _num(c.get("x"), 0, 1, 0.5), "y": _num(c.get("y"), 0, 1, 0.5),
            "w": _num(c.get("w"), 0.03, 1, 0.15), "h": _num(c.get("h"), 0.03, 1, 0.15),
            "mask": int(_num(c.get("mask"), 0, 0xFFFF, 0)) & sum(BUTTONS.values()),
            "output": "stick" if c.get("output") == "stick" else "dpad",
            "shape": c.get("shape") if c.get("shape") in SHAPES else "circle",
            "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#3a7bd5",
            "image": _data_url(c.get("image")), "image_png": _data_url(c.get("image_png")),
            "opacity": int(_num(c.get("opacity"), 0, 100, 45)),
            "opacity_pressed": int(_num(c.get("opacity_pressed"), 0, 100, 85)),
        })
    return {"version": 1, "enabled": bool(layout.get("enabled", True)),
            "hide_with_gamepad": bool(layout.get("hide_with_gamepad", True)), "controls": controls}


def read_saved(net, slug: str) -> dict | None:
    """The project's saved touch layout, or None if the user has never customized it."""
    project = net.project_row(slug, sync=False)
    row = net.project_store(project["id"]).one("SELECT value FROM settings WHERE key=?", KEY.format(project["id"]))
    if not row:
        return None
    try:
        return normalize(json.loads(row["value"]))
    except (ValueError, NetworkError):
        return None


def read(net, slug: str) -> dict:
    return read_saved(net, slug) or normalize(default_layout())


def save(net, slug: str, layout) -> dict:
    clean = normalize(layout)
    project = net.project_row(slug, sync=False)
    with net.project_store(project["id"]).tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (KEY.format(project["id"]), json.dumps(clean)))
    return clean


# ---------------------------------------------------------------- pictures

def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """An 8-bit RGB or RGBA PNG (what a browser's canvas writes), not interlaced: (width, height, RGBA)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise NetworkError("not a PNG")
    at, idat, head = 8, b"", None
    while at < len(data):
        n, kind = struct.unpack_from(">I4s", data, at)
        body = data[at + 8:at + 8 + n]
        at += 12 + n
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if not head:
        raise NetworkError("a PNG without a header")
    w, h, depth, color, _, _, interlace = head
    if depth != 8 or color not in (2, 6) or interlace or not (0 < w <= 4096 and 0 < h <= 4096):
        raise NetworkError("only 8-bit RGB or RGBA PNGs, not interlaced")
    bpp = 4 if color == 6 else 3
    raw, stride = zlib.decompress(idat), w * bpp
    out, prev = bytearray(), bytearray(stride)
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 0xFF
            elif f == 2:
                line[i] = (line[i] + b) & 0xFF
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        prev = line
        out += line if bpp == 4 else b"".join(bytes(line[i:i + 3]) + b"\xff" for i in range(0, stride, 3))
    return w, h, bytes(out)


def _shrink(w: int, h: int, rgba: bytes) -> tuple[int, int, bytes]:
    """At most MAX_IMAGE on a side, nearest pixel: the APK draws it at a few hundred pixels anyway."""
    scale = max(w, h) / MAX_IMAGE
    if scale <= 1:
        return w, h, rgba
    nw, nh = max(1, int(w / scale)), max(1, int(h / scale))
    out = bytearray()
    for y in range(nh):
        row = int(y * scale) * w
        for x in range(nw):
            i = (row + int(x * scale)) * 4
            out += rgba[i:i + 4]
    return nw, nh, bytes(out)


# a 5x7 font for the labels of a look nobody has drawn in the editor yet (the editor draws its own)
FONT = {
    "A": "01110100011000111111100011000110001", "B": "11110100011000111110100011000111110",
    "C": "01110100011000010000100001000101110", "D": "11110100011000110001100011000111110",
    "E": "11111100001000011110100001000011111", "L": "10000100001000010000100001000011111",
    "R": "11110100011000111110101001001010001", "S": "01111100001000001110000010000111110",
    "T": "11111001000010000100001000010000100", "Z": "11111000010001000100010001000011111",
    "^": "00100011101010100100001000010000100", "v": "00100001000010000100101010111000100",
    "<": "00010001000100011111010000010000010", ">": "01000001000001011111000100010001000",
}


def render_builtin(c: dict, size: int = 128) -> tuple[int, int, bytes]:
    """The built-in look of a control as RGBA: its shape in its colour, a light edge, its label in white."""
    w = max(8, min(MAX_IMAGE, round(size * c["w"] / c["h"])))
    h = size
    r, g, b = (int(c["color"][i:i + 2], 16) for i in (1, 3, 5))
    px = bytearray(w * h * 4)

    def put(x, y, col):
        i = (y * w + x) * 4
        px[i:i + 4] = bytes(col)

    for y in range(h):
        for x in range(w):
            u, v = (x + 0.5) / w * 2 - 1, (y + 0.5) / h * 2 - 1
            shape = c["shape"]
            if shape == "circle" or shape == "stick":
                d = math.hypot(u, v)
                inside, edge = d <= 1, d > 0.9
                if shape == "stick" and d < 0.35:
                    inside, edge = True, d > 0.3
            elif shape == "dpad":
                inside = (abs(u) < 0.33 or abs(v) < 0.33) and abs(u) <= 1 and abs(v) <= 1
                edge = inside and (abs(u) > 0.93 or abs(v) > 0.93 or (abs(u) > 0.27 and abs(v) > 0.27))
            else:
                rad = min(w, h) * (0.35 if shape == "rounded" else 0.15)
                du = max(0.0, abs(x + 0.5 - w / 2) - (w / 2 - rad))
                dv = max(0.0, abs(y + 0.5 - h / 2) - (h / 2 - rad))
                d = math.hypot(du, dv)
                inside, edge = d <= rad, d > rad - min(w, h) * 0.06
                if shape == "pedal" and inside and int((v + 1) * 6) % 2 and abs(u) < 0.7:
                    edge = True
            if inside:
                put(x, y, (min(255, r + 90), min(255, g + 90), min(255, b + 90), 255) if edge else (r, g, b, 235))
    text = [ch for ch in c["label"].upper() if ch in FONT][:5]
    if text:
        scale = max(1, min(h // 14, w // (6 * len(text) + 2)))
        x0, y0 = (w - (6 * len(text) - 1) * scale) // 2, (h - 7 * scale) // 2
        for n, ch in enumerate(text):
            for i, bit in enumerate(FONT[ch]):
                if bit == "1":
                    for dy in range(scale):
                        for dx in range(scale):
                            put(x0 + (n * 6 + i % 5) * scale + dx, y0 + (i // 5) * scale + dy, (255, 255, 255, 255))
    return w, h, bytes(px)


def picture(c: dict) -> tuple[int, int, bytes]:
    """What the APK shows for a control: the editor's drawing of it, else its look drawn here."""
    url = c.get("image_png") or c.get("image")
    if url:
        try:
            return _shrink(*decode_png(base64.b64decode(url.split(",", 1)[1])))
        except (NetworkError, ValueError, zlib.error, struct.error):
            pass
    return render_builtin(c)


def encode_png(w: int, h: int, rgba: bytes) -> bytes:
    """Encode 8-bit RGBA pixels as a PNG (for headless/CLI web & iOS exports whose editor hasn't rendered looks)."""
    rows = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def for_web(layout: dict | None) -> dict:
    """A self-contained JSON layout for web, iOS and any future HTML/WebView touchscreen target (`touch.json`):
    every control carries its rendered `image_png` data URL and drops redundant `image` data."""
    clean = normalize(layout or default_layout())
    controls = []
    for c in clean["controls"]:
        url = c.get("image_png") or c.get("image")
        if not url:
            w, h, rgba = render_builtin(c)
            url = "data:image/png;base64," + base64.b64encode(encode_png(w, h, rgba)).decode("ascii")
        controls.append({k: v for k, v in c.items() if k not in ("image", "image_png")} | {"image_png": url})
    return {"version": clean["version"], "enabled": clean["enabled"],
            "hide_with_gamepad": clean["hide_with_gamepad"], "controls": controls}


def pack(layout: dict | None) -> bytes:
    """The layout as glue.c reads it (lib/arm64-v8a/libtouch.so), little-endian:
    "DDT1", u32 flags (1 enabled, 2 hidden while a gamepad is used), u32 count, then per control:
    u8 kind (0 button, 1 stick, 2 dpad), u8 output (0 d-pad, 1 stick), u8 opacity, u8 opacity pressed (0-255),
    f32 x, y, w, h, u16 mask, u16 image width, u16 image height, u16 0, then width*height RGBA."""
    layout = normalize(layout or default_layout())
    flags = (1 if layout["enabled"] else 0) | (2 if layout["hide_with_gamepad"] else 0)
    out = b"DDT1" + struct.pack("<II", flags, len(layout["controls"]))
    for c in layout["controls"]:
        w, h, rgba = picture(c)
        out += struct.pack("<BBBBffffHHHH", KINDS.index(c["kind"]), c["output"] == "stick",
                           round(c["opacity"] * 2.55), round(c["opacity_pressed"] * 2.55),
                           c["x"], c["y"], c["w"], c["h"], c["mask"], w, h, 0) + rgba
    return out
