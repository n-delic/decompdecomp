"""Screenshot contact sheet generator (port/screenshot_sheet.py)."""
from __future__ import annotations

import json
from pathlib import Path

import png
import pytest

from decompnet.network import NetworkError
from decompnet.port import screenshot_sheet


def _write_rgb_png(path: Path, width: int, height: int, rgb: tuple[int, int, int]) -> None:
    row = bytes(rgb) * width
    with open(path, "wb") as fp:
        png.Writer(width=width, height=height, greyscale=False, bitdepth=8).write(fp, [row] * height)


def test_normalize_settings():
    assert screenshot_sheet.normalize_settings(None, None, None, " 120:A ") == {
        "count": 12,
        "interval": 2.0,
        "cols": 4,
        "input": "120:A",
    }
    assert screenshot_sheet.normalize_settings(2, 1.5, 6, "") == {
        "count": 2,
        "interval": 1.5,
        "cols": 2,
        "input": "",
    }
    with pytest.raises(NetworkError):
        screenshot_sheet.normalize_settings(0, 2, 4)
    with pytest.raises(NetworkError):
        screenshot_sheet.normalize_settings(12, 0.1, 4)
    with pytest.raises(NetworkError):
        screenshot_sheet.normalize_settings(12, 2, 10)


def test_compose_sheet_and_summary(tmp_path: Path):
    frames = []
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255)]
    for i, rgb in enumerate(colors):
        p = tmp_path / f"frame_{i:05d}.png"
        _write_rgb_png(p, 10, 8, rgb)
        frames.append(p)

    out_png = screenshot_sheet.folder(tmp_path) / "sheet.png"
    meta = screenshot_sheet.compose_sheet(frames, out_png, cols=3, pad=4)
    assert meta == {"width": 46, "height": 28, "tiles": 5, "cols": 3, "rows": 2, "tile_width": 10, "tile_height": 8}
    assert out_png.is_file()

    w, h, rows, _ = png.Reader(filename=str(out_png)).asRGB8()
    rows = [bytes(r) for r in rows]
    assert (w, h) == (46, 28)
    # Tile 0 at (4, 4) is red; tile 1 at (18, 4) is green; tile 3 at (4, 16) is yellow
    assert tuple(rows[4][4 * 3:5 * 3]) == (255, 0, 0)
    assert tuple(rows[4][18 * 3:19 * 3]) == (0, 255, 0)
    assert tuple(rows[16][4 * 3:5 * 3]) == (255, 255, 0)

    # summary() returns None without results.json, and returns the dict once both exist
    assert screenshot_sheet.summary(tmp_path) is None
    screenshot_sheet.results_file(tmp_path).write_text(
        json.dumps({"at": 100, "settings": {"count": 5, "interval": 2.0, "cols": 3, "input": ""}, **meta}),
        encoding="utf-8",
    )
    loaded = screenshot_sheet.summary(tmp_path)
    assert loaded is not None and loaded["tiles"] == 5 and screenshot_sheet.sheet_path(tmp_path) == out_png


def test_capture_fast_forwards_when_from_seconds_set(tmp_path: Path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from decompnet.port import frame_compare
    from decompnet.port.wasm import build as wasm_build
    from decompnet.port.wasm import play as wasm_play

    rom = tmp_path / "game.z64"
    rom.write_bytes(b"\x00" * 64)
    prog = tmp_path / "game"
    prog.write_bytes(b"")
    seen_env: dict[str, str] = {}

    class FakeProc:
        def __init__(self, cmd, cwd, env, **_kw):
            seen_env.update(env)
            fdir = Path(env["PORT_FRAMES"])
            for i in range(3):
                _write_rgb_png(fdir / f"frame_{i:05d}.png", 8, 8, (10 * i, 20, 30))

        def poll(self):
            return 0

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    net = SimpleNamespace(
        progress=SimpleNamespace(view=lambda: nullcontext()),
        project_row=lambda slug: {"root": str(tmp_path)},
        is_rom=lambda proj: True,
        console=lambda proj: SimpleNamespace(name="N64", port_kit=SimpleNamespace(wasm=tmp_path)),
    )
    monkeypatch.setattr(wasm_play, "game", lambda n, s: (tmp_path, {"platform": "n64"}, rom))
    monkeypatch.setattr(wasm_play, "inputs", lambda n, s, log=print: {})
    monkeypatch.setattr(wasm_build, "build", lambda *a, **kw: prog)
    monkeypatch.setattr(frame_compare, "retraces_per_second", lambda r: 60)
    monkeypatch.setattr(screenshot_sheet.subprocess, "Popen", FakeProc)

    res = screenshot_sheet.capture(net, "game", count=3, interval=2.0, cols=3, inputs="900:A,910:-", from_seconds=5000 / 60.0)
    assert res["tiles"] == 3
    assert seen_env["PORT_FAST_FORWARD_UNTIL"] == "5000"
    assert seen_env["PORT_FRAME_FROM_VI"] == "5000"
    assert seen_env["PORT_INPUT"] == "900:A,910:-"
    assert seen_env["PORT_INPUT_CLOCK"] == "vi"
