"""Capture a contact sheet of frames from the PC/Wasm port at a user-chosen interval (Porting tab).

Runs the built port headless in real time (`PORT_VTIME=0`), saving one frame every `interval` seconds up to `count`
frames, then stitches them into a single PNG contact sheet (`build/screenshots/sheet.png`) alongside `results.json`.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import png

from ..network import NetworkError

DEFAULT_COUNT = 12
DEFAULT_INTERVAL = 2.0
DEFAULT_COLS = 4
MIN_COUNT, MAX_COUNT = 1, 24
MIN_INTERVAL, MAX_INTERVAL = 0.5, 30.0
MIN_COLS, MAX_COLS = 1, 6
_PAD = 8
_BG = (24, 24, 28)


def folder(root: Path) -> Path:
    return Path(root) / "build" / "screenshots"


def results_file(root: Path) -> Path:
    return folder(root) / "results.json"


def sheet_path(root: Path) -> Path | None:
    path = folder(root) / "sheet.png"
    return path if path.is_file() else None


def normalize_settings(count=DEFAULT_COUNT, interval=DEFAULT_INTERVAL, cols=DEFAULT_COLS, inputs: str = "") -> dict:
    """Validate screenshot sheet settings from the UI or API."""
    try:
        n = int(count if count not in (None, "") else DEFAULT_COUNT)
        step = float(interval if interval not in (None, "") else DEFAULT_INTERVAL)
        c = int(cols if cols not in (None, "") else DEFAULT_COLS)
    except (TypeError, ValueError):
        raise NetworkError("Screenshot count, interval and columns must be numbers") from None
    if not MIN_COUNT <= n <= MAX_COUNT:
        raise NetworkError(f"Choose between {MIN_COUNT} and {MAX_COUNT} screenshots")
    if not MIN_INTERVAL <= step <= MAX_INTERVAL:
        raise NetworkError(f"Seconds between screenshots must be between {MIN_INTERVAL} and {MAX_INTERVAL}")
    if not MIN_COLS <= c <= MAX_COLS:
        raise NetworkError(f"Columns must be between {MIN_COLS} and {MAX_COLS}")
    return {"count": n, "interval": round(step, 2), "cols": min(c, n), "input": str(inputs or "").strip()[:20000]}


def compose_sheet(frame_paths: list[Path], out_png: Path, *, cols: int = DEFAULT_COLS, pad: int = _PAD) -> dict:
    """Stitch RGB PNG frames into a single grid contact sheet PNG."""
    if not frame_paths:
        raise NetworkError("No frames were captured to compose a contact sheet.")
    tiles = []
    for path in frame_paths:
        reader = png.Reader(filename=str(path))
        width, height, rows, _ = reader.asRGB8()
        tiles.append((width, height, [bytes(row) for row in rows]))

    tile_w, tile_h = tiles[0][0], tiles[0][1]
    use_cols = max(1, min(int(cols), len(tiles)))
    rows_n = (len(tiles) + use_cols - 1) // use_cols
    sheet_w = use_cols * tile_w + (use_cols + 1) * pad
    sheet_h = rows_n * tile_h + (rows_n + 1) * pad
    bg_row = bytes(_BG) * sheet_w
    canvas = [bytearray(bg_row) for _ in range(sheet_h)]

    for idx, (w, h, img_rows) in enumerate(tiles):
        r_idx, c_idx = divmod(idx, use_cols)
        x0 = pad + c_idx * (tile_w + pad)
        y0 = pad + r_idx * (tile_h + pad)
        copy_w = min(w, tile_w)
        copy_h = min(h, tile_h)
        for y in range(copy_h):
            canvas[y0 + y][x0 * 3:(x0 + copy_w) * 3] = img_rows[y][:copy_w * 3]

    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_png.with_suffix(".tmp")
    with open(tmp, "wb") as fp:
        png.Writer(width=sheet_w, height=sheet_h, greyscale=False, bitdepth=8).write(fp, canvas)
    os.replace(tmp, out_png)
    return {
        "width": sheet_w,
        "height": sheet_h,
        "tiles": len(tiles),
        "cols": use_cols,
        "rows": rows_n,
        "tile_width": tile_w,
        "tile_height": tile_h,
    }


def capture(net, slug: str, *, count: int = DEFAULT_COUNT, interval: float = DEFAULT_INTERVAL,
            cols: int = DEFAULT_COLS, inputs: str = "", from_seconds: float = 0.0, dev_boot: bool = False, log=print) -> dict:
    """Build (reusing cache) and run the port headless to capture a contact sheet PNG."""
    from . import frame_compare
    from .wasm import build as wasm_build
    from .wasm import play as wasm_play

    settings = normalize_settings(count, interval, cols, inputs)
    with net.progress.view():
        proj = net.project_row(slug)
        console = net.console(proj)
    if not net.is_rom(proj) or console.port_kit is None or console.port_kit.wasm is None:
        raise NetworkError(f"{console.name} has no PC/WebAssembly port build yet.")

    stop = getattr(log, "cancel_event", None) or threading.Event()
    report = getattr(log, "progress", None) or (lambda value: None)
    root = Path(proj["root"])
    out = folder(root)
    work = out / "work"
    frames_dir = work / "frames"
    shutil.rmtree(work, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    try:
        report({"phase": "Building the port", "step": 1, "steps": 3})
        repo, cfg, rom = wasm_play.game(net, slug)
        program = wasm_build.build(
            repo, console=cfg.get("platform", "n64"), log=log, **wasm_play.inputs(net, slug, log)
        )
        if stop.is_set():
            raise NetworkError("Stopped: no screenshot sheet was saved.")

        fps = frame_compare.retraces_per_second(rom)
        every = max(1, round(settings["interval"] * fps))
        start_s = max(0.0, float(from_seconds or 0.0))
        start_vi = max(0, round(start_s * fps))
        need = settings["count"]
        total_seconds = max(3, math.ceil(start_s + settings["count"] * settings["interval"]) + 4)

        env = {
            **os.environ,
            "PORT_FRAMES": str(frames_dir),
            "PORT_FRAME_EVERY": str(every),
            "PORT_VTIME": "0",
        }
        for key in ("PORT_LIVE", "PORT_WINDOW", "PORT_RT64", "PORT_FAST_FORWARD_UNTIL", "PORT_FRAME_FROM_VI", "PORT_DEV_BOOT"):
            env.pop(key, None)
        if dev_boot:
            from . import dev_boot as dev_boot_mod
            env.update(dev_boot_mod.environment(net, slug, work))
        if start_vi > 0:
            # Fast-forward straight to start_vi (skipping wall-clock sleep and PNG writes before start_vi) so high-VI
            # captures (e.g. from_vi=5000) finish in seconds instead of waiting in real time or slicing past 30fps swaps.
            env["PORT_FAST_FORWARD_UNTIL"] = str(start_vi)
            env["PORT_FRAME_FROM_VI"] = str(start_vi)
        if settings["input"]:
            env["PORT_INPUT"] = settings["input"].replace("\n", ",")
            env["PORT_INPUT_CLOCK"] = "vi"

        report({"phase": f"Capturing {settings['count']} screenshots (every {settings['interval']}s)",
                "step": 2, "steps": 3, "done": 0, "total": settings["count"]})
        if start_vi > 0:
            log(f"Fast-forwarding to VI {start_vi}, then capturing {settings['count']} screenshots every {settings['interval']}s ({every} frames)…")
        else:
            log(f"Running the port for up to {total_seconds}s, capturing every {settings['interval']}s ({every} frames)…")
        proc = subprocess.Popen(
            [str(program.resolve()), str(rom.resolve()), str(total_seconds)],
            cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        started = time.monotonic()
        last_seen = 0
        wall_limit = max(45, math.ceil(settings["count"] * settings["interval"] + start_s * 0.25) + 35)
        try:
            while proc.poll() is None and not stop.is_set():
                captured = len(list(frames_dir.glob("frame_*.png")))
                if captured != last_seen:
                    last_seen = captured
                    report({"phase": f"Captured {min(captured, settings['count'])} of {settings['count']} screenshots",
                            "step": 2, "steps": 3, "done": min(captured, settings["count"]), "total": settings["count"]})
                if captured >= need:
                    break
                if time.monotonic() - started > wall_limit:
                    break
                time.sleep(0.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

        if stop.is_set():
            raise NetworkError("Stopped: no screenshot sheet was saved.")

        files = sorted(frames_dir.glob("frame_*.png"))[:need]
        if not files:
            raise NetworkError(
                f"The port drew 0 frames in {total_seconds}s: try a longer interval/count or check the port build."
            )

        report({"phase": "Composing screenshot sheet", "step": 3, "steps": 3})
        out.mkdir(parents=True, exist_ok=True)
        meta = compose_sheet(files, out / "sheet.png", cols=settings["cols"])
        saved = {"at": time.time(), "settings": settings, **meta}
        tmp = results_file(root).with_suffix(".tmp")
        tmp.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        os.replace(tmp, results_file(root))
        log(f"Saved {meta['tiles']} screenshots ({meta['width']}x{meta['height']}) to build/screenshots/sheet.png")
        return summary(root) or saved
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summary(root: Path) -> dict | None:
    """The last captured screenshot sheet, if both results.json and sheet.png exist."""
    path = results_file(root)
    if sheet_path(root) is None or not path.is_file():
        return None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return saved if isinstance(saved, dict) else None
