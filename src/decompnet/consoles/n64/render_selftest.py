"""A test picture for the N64 port's renderer (consoles/n64/port_wasm/render.c), like LibUltraShip's `hello --check`:
one homemade display list draws a grid of 40x40 cells, each a behaviour that renderers got wrong (gSPForceMatrix,
G_MODIFYVTX, colour-indexed and IA textures through RGBA16 and IA16 palettes, IA4 and IA8 with the palette on and
off), and the cells' expected colours are written here beside them, so a wrong cell names itself. Every byte is made
here; nothing comes from a game. `tools/n64_render_selftest.py` draws it and writes the picture, the test is
tests/test_n64_port_render_selftest.py, and the Porting tab's Renderer self-test card runs `run_selftest` (the picture and
a pass or fail for each cell). tests/n64_render_selftest.py is this module under its old name.
"""

from __future__ import annotations

import base64
import struct
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from .render_kit import FB, SHADE, TEX, Gfx, H, Memory, W, build, matrix, run, vertex

CELL = 40
NO_DITHER = 3 << 6 | 6 << 9
RGBA16, IA16 = 2, 3                    # other mode H's palette type (G_TT_*)
RED, GREEN, GREY_HALF, WHITE, BLACK = (31, 0, 0), (0, 31, 0), (16, 16, 16), (31, 31, 31), (0, 0, 0)


@dataclass
class Cell:
    name: str
    col: int
    row: int
    halves: tuple[tuple[int, int, int], tuple[int, int, int]]   # expected left and right half (5-bit RGB)
    tolerance: int = 0

    def rects(self) -> list[tuple[int, int, int, int, tuple[int, int, int]]]:
        x, y = self.col * CELL, self.row * CELL
        return [(x, y, x + CELL // 2, y + CELL, self.halves[0]), (x + CELL // 2, y, x + CELL, y + CELL, self.halves[1])]


def _texel_image(size: int) -> bytes:
    """Eight rows of eight texels: the left four index 8 (or 0x8F), the right four 15 (or 0xFF)."""
    return (b"\x88\x88\xff\xff" if size == 0 else b"\x8f" * 4 + b"\xff" * 4) * 8


def _palette(size: int, kind: int) -> bytes:
    """Entries 8 / 0x8F and 15 / 0xFF set, the rest blue (RGBA16) or black (IA16)."""
    n = 16 if size == 0 else 256
    lo, hi = (8, 15) if size == 0 else (0x8F, 0xFF)
    entries = [0x003F if kind == RGBA16 else 0x0000] * n
    entries[lo], entries[hi] = (0xF801, 0x07C1) if kind == RGBA16 else (0x80FF, 0xFFFF)
    return b"".join(e.to_bytes(2, "big") for e in entries)


def _texrect(g: Gfx, x0: int, y0: int) -> None:
    x1, y1 = x0 + CELL, y0 + CELL
    g(0xE4000000 | (x1 * 4) << 12 | y1 * 4, (x0 * 4) << 12 | y0 * 4)
    g(0xE1000000, 0)
    g(0xF1000000, (int(8 / CELL * 1024) & 0xFFFF) << 16 | int(8 / CELL * 1024))


def _texture_cell(mem: Memory, g: Gfx, cell: Cell, fmt: int, size: int, palette: int) -> None:
    """One 8x8 texture of `fmt` (2 CI, 3 IA) and `size` (0: 4 bits, 1: 8 bits), the palette (0: none) of that type."""
    g.othermode(NO_DITHER | palette << 14, 0)
    g(*TEX)
    if palette:
        g(0xFD100000, 0x80000000 | mem.put(_palette(size, palette)))
        g(0xF5000100, 7 << 24)
        g(0xF0000000, 7 << 24 | ((16 if size == 0 else 256) - 1) << 14)
    g(0xFD000000 | fmt << 21 | size << 19 | 7, 0x80000000 | mem.put(_texel_image(size)))
    g(0xF5000000 | fmt << 21 | size << 19 | 1 << 9, 0)
    g(0xF4000000, (7 << 2) << 12 | 7 << 2)
    _texrect(g, cell.col * CELL, cell.row * CELL)


def _quad(mem: Memory, g: Gfx, x0: int, y0: int, x1: int, y1: int, rgba: int = 0xFF0000FF, modify=()) -> None:
    """Four vertices (a pixel position each), the (command word 0, word 1) G_MODIFYVTX pairs in `modify`, then the
    two triangles over them."""
    g(0x01000000 | 4 << 12 | 4 << 1, 0x80000000 | mem.put(b"".join(
        vertex(x, y, 0, rgba=rgba) for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])))
    for w0, w1 in modify:
        g(w0, w1)
    g(0x06000204, 0x00000406)


def _pixel_matrix(cx: int = 0, cy: int = 0) -> list[float]:
    """Vertices in pixels (origin at the screen's corner) to clip space; (cx, cy) moves the origin."""
    return [1 / 160, 0, 0, 0, 0, -1 / 120, 0, 0, 0, 0, 1, 0, cx / 160 - 1, 1 - cy / 120, 0, 1]


def scene() -> tuple[Memory, int, list[Cell]]:
    """The picture's memory, its task address and its cells."""
    mem = Memory()
    g = Gfx(mem)
    g.frame().fill(0)
    cells: list[Cell] = []
    textured = [
        ("CI4, RGBA16 palette", 2, 0, RGBA16, (RED, GREEN), 0),
        ("CI8, RGBA16 palette", 2, 1, RGBA16, (RED, GREEN), 0),
        ("CI4, IA16 palette", 2, 0, IA16, (GREY_HALF, WHITE), 1),
        ("CI8, IA16 palette", 2, 1, IA16, (GREY_HALF, WHITE), 1),
        ("IA4, RGBA16 palette on", 3, 0, RGBA16, (RED, GREEN), 0),
        ("IA8, RGBA16 palette on", 3, 1, RGBA16, (RED, GREEN), 0),
        ("IA4, palette off", 3, 0, 0, ((18, 18, 18), WHITE), 2),
        ("IA8, palette off", 3, 1, 0, (GREY_HALF, WHITE), 2),
    ]
    for i, (name, fmt, size, palette, halves, tol) in enumerate(textured):
        cell = Cell(name, i % 8, i // 8, halves, tol)
        _texture_cell(mem, g, cell, fmt, size, palette)
        cells.append(cell)
    ident = mem.put(matrix())
    g.othermode(6 << 9, 0)
    g(*SHADE)
    g(0xDA380007, 0x80000000 | mem.put(matrix(_pixel_matrix())))     # projection: pixels to clip space
    g(0xDA380003, 0x80000000 | ident)
    g(0xD9000000, 0x200000)
    # a plain quad (the control), then G_MODIFYVTX's colour on all four vertices, then its screen place
    cell = Cell("plain quad", 0, 1, (RED, RED))
    _quad(mem, g, CELL * 0, CELL, CELL * 1, CELL * 2)
    cells.append(cell)
    cell = Cell("G_MODIFYVTX colour", 1, 1, (GREEN, GREEN))
    _quad(mem, g, CELL * 1, CELL, CELL * 2, CELL * 2, modify=[(0x02100000 | v * 2, 0x00FF00FF) for v in range(4)])
    cells.append(cell)
    cell = Cell("G_MODIFYVTX screen place", 2, 1, (BLACK, BLACK))     # checked by the test: top left corner empty
    _quad(mem, g, CELL * 2, CELL, CELL * 3, CELL * 2,
          modify=[(0x02180000, ((CELL * 2 + CELL // 2) * 4) << 16 | (CELL + CELL // 2) * 4)])
    cells.append(cell)
    # the forced matrix last: it stays until the next G_MTX. Local coordinates (+-20) land in the cell by it alone.
    cell = Cell("gSPForceMatrix", 3, 1, (RED, RED))
    forced = mem.put(matrix(_pixel_matrix(3 * CELL + CELL // 2, CELL + CELL // 2)))
    g(0xDC380000 | 14, 0x80000000 | forced)
    _quad(mem, g, -CELL // 2, -CELL // 2, CELL // 2, CELL // 2)
    cells.append(cell)
    g(0xDF000000)
    return mem, g.end(), cells


def results(mem: Memory, cells: list[Cell]) -> list[dict]:
    """Every cell's verdict, in the grid's order: {name, col, row, expected, ok, detail} (the empty cells together as one
    row, "empty cells"), `detail` saying which pixel is wrong and what it is."""
    rows: list[dict] = []
    for cell in cells:
        left, right = cell.halves
        row = {"name": cell.name, "col": cell.col, "row": cell.row, "ok": True, "detail": "",
               "expected": f"left {left}, right {right}" if left != right else f"{left}"}
        if cell.name == "G_MODIFYVTX screen place":     # the moved corner leaves the cell's top left empty
            x, y = cell.col * CELL, cell.row * CELL
            row["expected"] = "top left empty, the moved corner drawn"
            if mem.pixel(x + 4, y + 4) != BLACK or mem.pixel(x + CELL - 6, y + CELL - 6)[0] == 0:
                row.update(ok=False, detail="the moved corner must leave the cell's top left empty")
        else:
            for x0, y0, x1, y1, want in cell.rects():
                for x, y in [(x0 + 4, y0 + 4), (x1 - 4, y0 + 4), (x0 + 4, y1 - 4), (x1 - 4, y1 - 4), ((x0 + x1) // 2, (y0 + y1) // 2)]:
                    got = mem.pixel(x, y)
                    if any(abs(a - b) > cell.tolerance for a, b in zip(got, want)):
                        row.update(ok=False, detail=f"pixel {x},{y} is {got}, expected {want}")
                        break
                if not row["ok"]:
                    break
        rows.append(row)
    drawn = {(c.col, c.row) for c in cells}
    stray = [f"{col},{row}" for row in range(H // CELL) for col in range(W // CELL) if (col, row) not in drawn
             and any(mem.pixel(x, y) != BLACK for x, y in [(col * CELL + 4, row * CELL + 4), (col * CELL + CELL - 4, row * CELL + CELL - 4),
                                                           (col * CELL + CELL // 2, row * CELL + CELL // 2)])]
    rows.append({"name": "empty cells", "col": -1, "row": -1, "expected": "black", "ok": not stray,
                 "detail": f"cells {'; '.join(stray)} are not black" if stray else ""})
    return rows


def check(mem: Memory, cells: list[Cell]) -> list[str]:
    """What differs from the cells' colours, each as a sentence naming its cell; none when the picture is right."""
    return [f"{r['name']} (column {r['col']}, row {r['row']}): {r['detail']}" for r in results(mem, cells) if not r["ok"]]


def draw(folder: Path, render: Path | None = None) -> tuple[Memory, list[Cell]] | None:
    """Build the renderer (or the copy `render` names) into `folder`, run the picture; None without a C compiler."""
    program = build(folder, render=render)
    if not program:
        return None
    mem, task, cells = scene()
    out, _ = run(program, mem, folder, task)
    return out, cells


def rgb(mem: Memory) -> bytes:
    """The frame as 8-bit RGB (W x H) for a picture file."""
    return b"".join(bytes((v << 3 | v >> 2) for v in mem.pixel(x, y)) for y in range(H) for x in range(W))


def png(width: int, height: int, data: bytes) -> bytes:
    """8-bit RGB rows as a PNG file."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\0" + data[y * width * 3:(y + 1) * width * 3] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def run_selftest(render: Path | None = None) -> dict | None:
    """The self-test for the Porting tab: {ok, cells (results()), picture (a PNG data URL), size}; None without a C
    compiler. `render` runs another copy of render.c (a test breaks one on purpose)."""
    with tempfile.TemporaryDirectory() as folder:
        drawn = draw(Path(folder), render)
    if drawn is None:
        return None
    mem, cells = drawn
    rows = results(mem, cells)
    picture = "data:image/png;base64," + base64.b64encode(png(W, H, rgb(mem))).decode()
    return {"ok": all(r["ok"] for r in rows), "cells": rows, "picture": picture, "size": [W, H], "cell": CELL}


__all__ = ["Cell", "check", "draw", "png", "results", "rgb", "run_selftest", "scene", "FB"]
