"""Draw the N64 port renderer's self-test picture and say which of its cells are wrong.

    uv run python tools/n64_render_selftest.py [--out selftest.png]

One homemade display list (tests/n64_render_selftest.py) is run through consoles/n64/port_wasm/render.c: a grid of cells
for gSPForceMatrix, G_MODIFYVTX, colour-indexed and IA textures through RGBA16 and IA16 palettes, and IA4/IA8 with the
palette on and off. Each cell's expected colours are written beside it; the exit status is 1 when any differs. Needs a C
compiler; no game data is read.
"""

from __future__ import annotations

import argparse
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.n64_render_kit import H, W  # noqa: E402
from tests.n64_render_selftest import check, draw, rgb  # noqa: E402


def png(width: int, height: int, data: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\0" + data[y * width * 3:(y + 1) * width * 3] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("n64_render_selftest.png"))
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        drawn = draw(Path(folder))
    if drawn is None:
        print("No C compiler found (cc, clang or gcc).", file=sys.stderr)
        return 2
    mem, cells = drawn
    args.out.write_bytes(png(W, H, rgb(mem)))
    wrong = check(mem, cells)
    for line in wrong:
        print(line)
    print(f"{len(cells) - len({w.split(' (')[0] for w in wrong})} of {len(cells)} cells right; picture in {args.out}")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
