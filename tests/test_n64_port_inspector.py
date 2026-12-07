"""The browser port's inspector (port/wasm/inspector.py, consoles/n64/port_wasm/web/inspector.js): the project's watch list,
what an export carries (and a release leaves out), and the page's reading of RAM and display lists, which run under node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet.network import NetworkError
from decompnet.port.wasm import inspector, web
from decompnet.structs import FieldGuess, Layout

KIT = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def test_a_watch_list_takes_symbols_and_addresses_and_refuses_what_the_page_couldnt_read():
    symbols = {"gScore": 0x80123450}
    out = inspector.normalize({"watch": [{"address": "gScore", "type": "s16"},
                                         {"name": "p", "address": "0x80200000", "type": "ptr", "count": 4, "stride": 0x20,
                                          "fields": [{"name": "x", "offset": 4, "type": "f32"}]}]}, symbols)
    assert out["watch"][0] == {"name": "gScore", "address": 0x80123450, "type": "s16"}
    assert out["watch"][1]["count"] == 4 and out["watch"][1]["fields"] == [{"name": "x", "offset": 4, "type": "f32"}]
    for bad in ({"address": "nope"}, {"address": 0x1000}, {"address": 0x80000000, "type": "u128"},
                {"address": 0x80000000, "count": 0}, {"address": 0x80000000, "fields": [{"offset": "a"}]}):
        with pytest.raises(NetworkError):
            inspector.normalize({"watch": [bad]}, symbols)
    assert inspector.normalize(None)["watch"] == []


def test_guess_structs_layout_becomes_watched_fields():
    layout = Layout(root=1, functions={1}, members=[], pointed_from=[], fields=[
        FieldGuess(8, 4, "f", {1}, {}), FieldGuess(0, 4, "u", {1}, {}, points_to=3), FieldGuess(4, 2, "s", {1}, {}),
        FieldGuess(16, 16, "v", {1}, {})])
    assert inspector.fields_from_layout(layout) == [{"name": "f0", "offset": 0, "type": "ptr"},
                                                    {"name": "f4", "offset": 4, "type": "s16"},
                                                    {"name": "f8", "offset": 8, "type": "f32"}]


def test_for_web_resolves_and_lists_the_symbols():
    out = inspector.for_web({"watch": [{"address": "b", "type": "u8"}]}, {"b": 0x80000010, "a": 0x80000004})
    assert out["watch"][0]["address"] == 0x80000010 and out["symbols"] == [["a", 0x80000004], ["b", 0x80000010]]


def _built(tmp_path):
    folder = tmp_path / "web"
    folder.mkdir()
    for name in ("index.html", "play.js", "inspector.js", "runtime.js"):
        (folder / name).write_text("x")
    return folder


def test_a_browser_export_carries_the_inspector_and_a_release_leaves_it_out(tmp_path):
    built = _built(tmp_path)
    full = web.export(built, tmp_path / "debug", debug_tools=True)
    assert (full / "inspector.js").is_file() and json.loads((full / "inspector.json").read_text())["watch"] == []
    config = inspector.for_web({"watch": [{"address": "0x80000100", "type": "u32"}]})
    with_list = web.export(built, tmp_path / "debug2", debug_tools=True, inspector_config=config)
    assert json.loads((with_list / "inspector.json").read_text())["watch"][0]["address"] == 0x80000100
    release = web.export(built, tmp_path / "release", debug_tools=False)
    assert not (release / "inspector.js").exists() and not (release / "inspector.json").exists()


def test_the_page_loads_the_inspector_only_if_the_build_has_it():
    play = (KIT / "web" / "play.js").read_text()
    assert 'import("./inspector.js")' in play and 'from "./inspector.js"' not in play  # a release has no such file
    host = (KIT / "host.c").read_text()
    assert "port_web_last_task" in host and "port_web_task_count" in host


def _run(script: str):
    done = subprocess.run(["node", "--input-type=module", "-e",
                           f'import * as s from "{(KIT / "web" / "inspector.js").as_uri()}";\n{script}'],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@node
def test_values_structs_and_arrays_are_read_big_endian_at_the_games_addresses():
    out = _run("""
const buf = new ArrayBuffer(0x1000), v = new DataView(buf);
v.setUint32(0x100, 0xFFFFFFFE); v.setFloat32(0x104, 1.5); v.setInt16(0x108, -3); v.setUint32(0x10C, 0x80123456);
const log = {};
log.s32 = s.formatValue(s.readValue(v, 0x100, "s32"), "s32");
log.f = s.readEntry(v, { name: "o", address: 0x100, type: "u32", fields: [{ name: "a", offset: 4, type: "f32" }, { name: "p", offset: 0xC, type: "ptr" }] }).map((r) => r.label + "=" + r.text);
log.arr = s.readEntry(v, { name: "h", address: 0x108, type: "s16", count: 2, stride: 4 }).map((r) => r.text);
log.outside = s.readValue(v, 0x5000, "u8");
log.resolve = [s.resolve("gA", [["gA", 0x80000010]]), s.resolve("0x80123456"), s.resolve("12345678"), s.resolve("nothing")];
console.log(JSON.stringify(log));
""")
    assert out["s32"] == "-2 (0xFFFFFFFE)"
    assert out["f"] == ["o.a=1.5", "o.p=0x80123456"]
    assert out["arr"][0].startswith("-3 ")
    assert out["outside"] is None and out["resolve"] == [0x80000010, 0x80123456, None, None]


@node
def test_a_display_list_is_decoded_with_its_calls_segments_and_counts():
    # the page's memory is the game's own address space: the game's address is the byte's index in the DataView
    out = _run("""
const buf = new ArrayBuffer(0x80010000), v = new DataView(buf);
const A = 0x80000000, task = A + 0x100, main = A + 0x2000, sub = A + 0x3000;
v.setUint32(task + 24, A + 0x1F0000);              // its microcode's data: out of range, so F3DEX2 is assumed
v.setUint32(task + 48, main);
const put = (a, w0, w1) => { v.setUint32(a, w0); v.setUint32(a + 4, w1); };
put(main + 0, 0xDB060000, 0x00003000);              // SETSEGMENT 0 -> 0x3000
put(main + 8, 0x01008008, 0x00004000);              // VTX
put(main + 16, 0x05020406, 0);                      // TRI1
put(main + 24, 0xDE000000, 0x00000000);             // DL segment 0, offset 0: sub
put(main + 32, 0xDF000000, 0);                      // ENDDL
put(sub + 0, 0x06000204, 0);                        // TRI2
put(sub + 8, 0xDF000000, 0);                        // ENDDL
const d = s.decodeDisplayList(v, task);
// a task whose microcode data names a 1.x version is decoded as GBI 1 (its own opcodes)
const task2 = A + 0x180, data = 0x5000, text = "RSP Gfx ucode F3DEX  fifo 1.23";
for (let i = 0; i < text.length; i++) v.setUint8(A + data + i, text.charCodeAt(i));
v.setUint32(task2 + 24, data); v.setUint32(task2 + 48, A + 0x6000);
put(A + 0x6000, 0xBF000000, 0); put(A + 0x6008, 0xB8000000, 0);
const d2 = s.decodeDisplayList(v, task2);
console.log(JSON.stringify({ uc: d.ucode, names: d.lines.map((l) => l.depth + l.name), counts: d.counts,
  one: [d2.ucode, d2.lines.map((l) => l.name), d2.counts.triangles] }));
""")
    assert out["uc"] == "F3DEX2"
    assert out["names"] == ["0MOVEWORD", "0VTX", "0TRI1", "0DL", "1TRI2", "1ENDDL", "0ENDDL"]
    assert out["counts"]["triangles"] == 3 and out["counts"]["calls"] == 1
    assert out["one"] == ["F3DEX", ["TRI1", "ENDDL"], 1]
