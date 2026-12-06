"""Touch controls for the Android export (port/wasm/touch.py): the editor's layout checked, kept per project, its
pictures read, and packed for glue.c."""

import base64
import struct
import zlib

import pytest

from decompnet.port.wasm import touch


def _png(w, h, rgba, filt=1):
    rows = b"".join(bytes([0]) + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    if filt:  # a Sub-filtered copy of the same rows, as browsers write
        out = bytearray()
        for y in range(h):
            row = rgba[y * w * 4:(y + 1) * w * 4]
            out += bytes([1]) + bytes((row[i] - (row[i - 4] if i >= 4 else 0)) & 0xFF for i in range(len(row)))
        rows = bytes(out)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def test_the_default_layout_is_valid_and_has_a_stick_and_a():
    layout = touch.normalize(touch.default_layout())
    kinds = {c["kind"] for c in layout["controls"]}
    assert "stick" in kinds and any(c["mask"] == touch.BUTTONS["A"] for c in layout["controls"])


def test_normalize_clamps_and_drops_what_it_doesnt_know():
    layout = touch.normalize({"controls": [{"kind": "rocket", "x": 7, "y": -1, "w": 0, "mask": 0x1FFFF,
                                            "opacity": 300, "color": "red", "image": "javascript:x", "extra": 1}]})
    c = layout["controls"][0]
    assert c["kind"] == "button" and c["x"] == 1 and c["y"] == 0 and c["w"] == 0.03
    assert c["mask"] == 0xFF3F and c["opacity"] == 100 and c["color"] == "#3a7bd5" and c["image"] == ""
    assert "extra" not in c
    with pytest.raises(Exception):
        touch.normalize({"controls": [{}] * 41})


def test_a_pedal_for_a_with_its_own_opacities():
    pedal = {"kind": "button", "label": "GAS", "x": 0.9, "y": 0.7, "w": 0.12, "h": 0.3, "mask": touch.BUTTONS["A"],
             "shape": "pedal", "opacity": 20, "opacity_pressed": 90}
    c = touch.normalize({"controls": [pedal]})["controls"][0]
    assert c["shape"] == "pedal" and (c["opacity"], c["opacity_pressed"]) == (20, 90)


def test_the_browsers_png_is_read_with_its_filters():
    rgba = bytes(range(48))  # 4x3 pixels
    for filt in (0, 1):
        assert touch.decode_png(_png(4, 3, rgba, filt)) == (4, 3, rgba)


def test_pack_holds_each_control_and_its_picture():
    rgba = bytes([255, 0, 0, 128]) * 4
    url = "data:image/png;base64," + base64.b64encode(_png(2, 2, rgba)).decode()
    layout = {"enabled": True, "hide_with_gamepad": False, "controls": [
        {"kind": "button", "x": 0.9, "y": 0.7, "w": 0.1, "h": 0.2, "mask": 0x8000, "image_png": url,
         "opacity": 20, "opacity_pressed": 100},
        {"kind": "dpad", "output": "stick", "x": 0.1, "y": 0.7, "w": 0.3, "h": 0.3, "shape": "dpad", "label": "<"}]}
    data = touch.pack(layout)
    assert data[:4] == b"DDT1" and struct.unpack_from("<II", data, 4) == (1, 2)
    kind, output, alpha, pressed, x, y, w, h, mask, iw, ih, _ = struct.unpack_from("<BBBBffffHHHH", data, 12)
    assert (kind, output, alpha, pressed, mask, iw, ih) == (0, 0, 51, 255, 0x8000, 2, 2)
    assert data[40:56] == rgba
    kind, output = struct.unpack_from("<BB", data, 56)
    assert (kind, output) == (2, 1)  # drawn here, as nobody drew it in the editor


def test_an_unreadable_picture_falls_back_to_the_shape():
    c = touch.normalize({"controls": [{"image_png": "data:image/png;base64,AAAA", "label": "A"}]})["controls"][0]
    w, h, rgba = touch.picture(c)
    assert h == 128 and len(rgba) == w * h * 4 and any(rgba[3::4])


def test_the_layout_is_kept_per_project(tmp_path):
    import sqlite3

    class Store:
        def __init__(self):
            self.db = sqlite3.connect(":memory:")
            self.db.row_factory = sqlite3.Row
            self.db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")

        def one(self, sql, *args):
            return self.db.execute(sql, args).fetchone()

        def tx(self):
            return self.db

    class Net:
        store = Store()

        def project_row(self, slug, sync=True):
            return {"id": 7}

        def project_store(self, pid):
            return self.store
    net = Net()
    assert touch.read(net, "rally") == touch.normalize(touch.default_layout())
    saved = touch.save(net, "rally", {"controls": [{"kind": "stick", "x": 0.2}], "enabled": False})
    assert touch.read(net, "rally") == saved and saved["enabled"] is False


def test_encode_png_round_trips_and_for_web_renders_missing_images():
    rgba = bytes([10, 20, 30, 255, 40, 50, 60, 128]) * 2
    assert touch.decode_png(touch.encode_png(2, 2, rgba)) == (2, 2, rgba)
    web_layout = touch.for_web({"enabled": True, "hide_with_gamepad": True, "controls": [
        {"kind": "button", "label": "GAS", "shape": "pedal", "mask": touch.BUTTONS["A"],
         "opacity": 20, "opacity_pressed": 90},
    ]})
    ctrl = web_layout["controls"][0]
    assert ctrl["image_png"].startswith("data:image/png;base64,") and "image" not in ctrl
    w, h, pixels = touch.decode_png(base64.b64decode(ctrl["image_png"].split(",", 1)[1]))
    assert h == 128 and len(pixels) == w * h * 4


def test_web_and_ios_exports_bundle_custom_touch_json(tmp_path):
    import json

    from decompnet.port.wasm import ios, web

    browser = tmp_path / "browser"
    browser.mkdir()
    for name in ("index.html", "play.js", "gl.js", "runtime.js", "touch.js", "settings.js", "touch.css", "build.json"):
        (browser / name).write_text("{}" if name.endswith(".json") else name)
    layout = {"enabled": True, "hide_with_gamepad": True, "controls": [
        {"kind": "button", "label": "GAS", "x": 0.9, "y": 0.7, "w": 0.12, "h": 0.3, "mask": touch.BUTTONS["A"],
         "shape": "pedal", "opacity": 20, "opacity_pressed": 90},
    ]}
    web_out = web.export(browser, tmp_path / "web-out", touch_layout=layout)
    web_touch = json.loads((web_out / "touch.json").read_text())
    assert web_touch["controls"][0]["label"] == "GAS" and web_touch["controls"][0]["opacity"] == 20
    ios.package(browser, tmp_path / "ios-out", "Rally 64", touch_layout=layout)
    ios_touch = json.loads((tmp_path / "ios-out" / "Game" / "Web" / "touch.json").read_text())
    assert ios_touch["controls"][0]["label"] == "GAS" and ios_touch["controls"][0]["opacity_pressed"] == 90


def test_all_touchscreen_exports_share_export_kinds():
    assert set(touch.EXPORT_KINDS) >= {"android", "ios", "web"}
