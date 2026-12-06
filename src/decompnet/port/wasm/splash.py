"""The optional splash screen of an exported port (port option "Splash screen", options.py, docs/PORTING.md): a card
shown before the game's own boot logos, or over them while the game boots, so a port can open with its own title. The
choice is "Original" (nothing), a card of plain text (the game's title, or the words the project gives) or an image the
user supplies. Nothing third-party is shipped: the text card is drawn here from a built-in font, and an image is the
user's own.

One 4:3 picture (640 x 480, the console's own shape) is made for each export and carried as `splash.png` (the browser
build and the iPhone/iPad project) or `splash.bin` (the window builds: a 16-byte header, then the raw RGBA pixels, which
window/splash.h reads with no image decoder).
"""

from __future__ import annotations

import base64
import re
import struct

from ...network import NetworkError
from . import touch

WIDTH, HEIGHT = 640, 480
MAGIC = b"DDSP"
MODES = {"BEFORE": 1, "INSTEAD": 2}
MAX_TEXT, MAX_IMAGE = 60, 1_500_000
BACKGROUND, INK, ACCENT = (14, 16, 22), (240, 240, 240), (201, 162, 39)
# The settings menu's 5 x 7 font (window/settings.h), columns top bit first: capitals, digits and a few marks.
FONT = {
    ' ': (0, 0, 0, 0, 0), '.': (64, 96, 0, 0, 0), ':': (0, 54, 54, 0, 0), '-': (8, 8, 8, 8, 8),
    '/': (64, 48, 8, 6, 1), '%': (98, 100, 8, 19, 35), '>': (0, 65, 34, 20, 8), '<': (8, 20, 34, 65, 0),
    '0': (62, 81, 73, 69, 62), '1': (0, 66, 127, 64, 0), '2': (66, 97, 81, 73, 70), '3': (33, 65, 69, 75, 49),
    '4': (24, 20, 18, 127, 16), '5': (39, 69, 69, 69, 57), '6': (60, 74, 73, 73, 48), '7': (1, 113, 9, 5, 3),
    '8': (54, 73, 73, 73, 54), '9': (6, 73, 73, 41, 30), 'A': (126, 17, 17, 17, 126), 'B': (127, 73, 73, 73, 54),
    'C': (62, 65, 65, 65, 34), 'D': (127, 65, 65, 34, 28), 'E': (127, 73, 73, 73, 65), 'F': (127, 9, 9, 9, 1),
    'G': (62, 65, 73, 73, 122), 'H': (127, 8, 8, 8, 127), 'I': (0, 65, 127, 65, 0), 'J': (32, 64, 65, 63, 1),
    'K': (127, 8, 20, 34, 65), 'L': (127, 64, 64, 64, 64), 'M': (127, 2, 12, 2, 127), 'N': (127, 4, 8, 16, 127),
    'O': (62, 65, 65, 65, 62), 'P': (127, 9, 9, 9, 6), 'Q': (62, 65, 81, 33, 94), 'R': (127, 9, 25, 41, 70),
    'S': (70, 73, 73, 73, 49), 'T': (1, 1, 127, 1, 1), 'U': (63, 64, 64, 64, 63), 'V': (31, 32, 64, 32, 31),
    'W': (63, 64, 56, 64, 63), 'X': (99, 20, 8, 20, 99), 'Y': (7, 8, 112, 8, 7), 'Z': (97, 81, 73, 69, 67),
}


def check_image(value) -> str:
    """The user's image as the card keeps it: "" for none, else a PNG data URL a browser made (the card converts any picture
    it is given to a PNG of at most 640 x 480 first), checked to decode."""
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"data:image/png;base64,[A-Za-z0-9+/=]+", value):
        raise NetworkError("The splash image must be a PNG: choose a picture in the card and it is converted.")
    if len(value) > MAX_IMAGE:
        raise NetworkError("The splash image is too large: use one of at most about 1 MB.")
    try:
        touch.decode_png(base64.b64decode(value.split(",", 1)[1]))
    except Exception as error:  # noqa: BLE001  any way a PNG can fail to read
        raise NetworkError(f"The splash image couldn't be read ({error}): use an 8-bit RGB or RGBA PNG.") from error
    return value


def _blank() -> bytearray:
    return bytearray(bytes((*BACKGROUND, 255)) * (WIDTH * HEIGHT))


def _lines(text: str, scale: int) -> list[str]:
    """The text wrapped to the card's width at `scale` (a pixel of the font is scale by scale), words kept whole."""
    room = (WIDTH - 80) // (6 * scale)
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if len(trial) <= room or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return [*lines, line] if line else lines


def text_card(text: str) -> tuple[int, int, bytes]:
    """A plain card: the text in the built-in font, centred, over a dark background with a thin rule above and below."""
    text = " ".join(str(text).upper().split())[:MAX_TEXT] or "GAME"
    text = "".join(ch if ch in FONT else " " for ch in text)
    scale = 8
    while scale > 2 and (len(_lines(text, scale)) * 10 * scale > HEIGHT - 160 or max(map(len, _lines(text, scale))) * 6 * scale > WIDTH - 80):
        scale -= 1
    lines = _lines(text, scale)
    px = _blank()

    def put(x, y, color):
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            px[(y * WIDTH + x) * 4:(y * WIDTH + x) * 4 + 3] = bytes(color)

    top = (HEIGHT - len(lines) * 10 * scale) // 2
    for n, line in enumerate(lines):
        left = (WIDTH - len(line) * 6 * scale + scale) // 2
        for i, ch in enumerate(line):
            for col, bits in enumerate(FONT.get(ch, FONT[" "])):
                for row in range(7):
                    if bits >> row & 1:
                        for dy in range(scale):
                            for dx in range(scale):
                                put(left + (i * 6 + col) * scale + dx, top + n * 10 * scale + row * scale + dy, INK)
    for y in (top - 3 * scale, top + len(lines) * 10 * scale + scale):
        for x in range(WIDTH // 4, WIDTH * 3 // 4):
            for t in range(max(1, scale // 3)):
                put(x, y + t, ACCENT)
    return WIDTH, HEIGHT, bytes(px)


def image_card(png: bytes) -> tuple[int, int, bytes]:
    """The user's picture fitted inside the card (never cropped, never stretched), on black, nearest-neighbour."""
    w, h, rgba = touch.decode_png(png)
    scale = min(WIDTH / w, HEIGHT / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    px = bytearray(bytes((0, 0, 0, 255)) * (WIDTH * HEIGHT))
    x0, y0 = (WIDTH - nw) // 2, (HEIGHT - nh) // 2
    for y in range(nh):
        sy = min(h - 1, y * h // nh)
        for x in range(nw):
            sx = min(w - 1, x * w // nw)
            r, g, b, a = rgba[(sy * w + sx) * 4:(sy * w + sx) * 4 + 4]
            o = ((y0 + y) * WIDTH + x0 + x) * 4  # over black: a picture with transparency shows black through it
            px[o:o + 4] = bytes((r * a // 255, g * a // 255, b * a // 255, 255))
    return WIDTH, HEIGHT, bytes(px)


def card(title: str, text: str = "", image: str = "") -> tuple[int, int, bytes]:
    """The splash picture: the user's image if they gave one, else their words, else the game's title."""
    if image:
        return image_card(base64.b64decode(image.split(",", 1)[1]))
    return text_card(text or title)


def export_files(options: dict | None, title: str) -> dict:
    """What an export carries for the splash: {} for "Original", else {"png": bytes, "window": bytes}."""
    if not options or options.get("splash") not in MODES:
        return {}
    w, h, rgba = card(title, options.get("splash_text") or "", options.get("splash_image") or "")
    seconds = float(options.get("splash_seconds") or 3)
    return {"png": touch.encode_png(w, h, rgba),
            "window": MAGIC + struct.pack("<III", MODES[options["splash"]], round(seconds * 10), 0) + rgba}
