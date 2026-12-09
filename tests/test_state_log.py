"""Check state (port/state_log.py, app/state_check.py): the structs of both sides read from RAM and the first difference
named. Small synthetic RAM images stand in for the emulator's and the port's dumps."""
from __future__ import annotations

import json
import struct

import pytest

from decompnet.app import state_check
from decompnet.network import NetworkError
from decompnet.port import state_log as sl


def put(mem: bytearray, address: int, *values: int) -> None:
    for i, v in enumerate(values):
        struct.pack_into(">I", mem, (address & sl.RAM_MASK) + 4 * i, v & 0xFFFFFFFF)


def test_parse_regions_resolves_symbols_and_reads_words_by_default():
    regions = sl.parse_regions("# players\nplayer gPlayer 0x10 2\nscore 80100000 8", {"gPlayer": 0x80200000}.get)
    assert [(r.name, r.address, r.size, r.count) for r in regions] == [("player", 0x80200000, 16, 2), ("score", 0x80100000, 8, 1)]
    assert regions[0].address == 0x80200000 and regions[0].count == 2
    assert [f.name for f in regions[1].fields] == ["+0x0", "+0x4"]


def test_parse_regions_says_which_line_is_wrong():
    with pytest.raises(NetworkError, match="Line 2.*gNothing"):
        sl.parse_regions("a 80100000 4\nb gNothing 4", lambda name: None)
    with pytest.raises(NetworkError, match="Line 1"):
        sl.parse_regions("just-a-name")
    with pytest.raises(NetworkError, match="same name"):
        sl.parse_regions("a 80100000 4\na 80100010 4")


def test_layout_fields_name_floats_signs_and_pointers():
    from decompnet.structs import FieldGuess, Layout
    layout = Layout(1, [FieldGuess(0, 4, "f", {1}, {}), FieldGuess(4, 2, "s", {1}, {}), FieldGuess(8, 4, "u", {1}, {}, points_to=2),
                        FieldGuess(16, 16, "v", {1}, {})], {1}, [], [])
    fields = sl.layout_fields(layout)
    assert [(f.name, f.size, f.kind) for f in fields[:3]] == [("+0x0", 4, "f"), ("+0x4", 2, "s"), ("+0x8", 4, "p")]
    assert [f.offset for f in fields[3:]] == [16, 20, 24, 28]
    regions = sl.parse_regions("obj 80100000 - 1", None, lambda address: layout)
    assert regions[0].size == 32


def test_first_difference_names_the_frame_object_and_field():
    regions = sl.parse_regions("enemy 80100000 8 3")
    a, b = {}, {}
    for frame in (600, 601, 602):
        mem = bytearray(0x800000)
        put(mem, 0x80100000, 1, 2, 3, 4, 5, 6)
        a[frame] = sl.capture(bytes(mem), regions)
        if frame >= 601:
            put(mem, 0x80100008, 3, 9 if frame == 601 else 8)  # enemy[1].+0x4 differs from frame 601
        if frame == 602:
            put(mem, 0x80100000, 7)  # and enemy[0].+0x0 from 602
        b[frame] = sl.capture(bytes(mem), regions)
    result = sl.diff(regions, a, b)
    assert result["frames"] == 3 and result["differing_frames"] == 2 and result["differences"] == 3
    first = result["first"]
    assert (first["frame"], first["key"], first["address"]) == (601, "enemy[1].+0x4", 0x8010000C)
    assert (first["console_raw"], first["port_raw"]) == (4, 9)
    assert sl.describe(first) == "Frame 601: enemy[1].+0x4 (0x8010000C) is 4 on the console and 9 in the port"
    assert result["by_region"] == {"enemy": {"differences": 3, "first_frame": 601}}


def test_identical_logs_have_no_first_difference_and_frames_one_side_lacks_are_listed():
    regions = sl.parse_regions("x 80100000 4")
    mem = bytes(0x800000)
    same = {1: sl.capture(mem, regions), 2: sl.capture(mem, regions)}
    result = sl.diff(regions, same, {1: same[1], 3: same[2]})
    assert result["first"] is None and result["frames"] == 1 and result["only"] == [2, 3]


def test_pointers_are_skipped_unless_asked_and_floats_show_their_value():
    pointer = sl.Field("+0x0", 0, 4, "p")
    real = sl.Field("+0x4", 4, 4, "f")
    regions = [sl.Region("o", 0x80100000, 8, 1, [pointer, real])]
    a = {1: {"o.+0x0": 0x80200000, "o.+0x4": struct.unpack(">I", struct.pack(">f", 1.5))[0]}}
    b = {1: {"o.+0x0": 0x80300000, "o.+0x4": struct.unpack(">I", struct.pack(">f", 2.5))[0]}}
    assert [d["key"] for d in sl.diff(regions, a, b)["list"]] == ["o.+0x4"]
    assert sl.diff(regions, a, b)["list"][0]["port"].startswith("2.5 ")
    assert [d["key"] for d in sl.diff(regions, a, b, pointers=True)["list"]] == ["o.+0x0", "o.+0x4"]


def test_signed_fields_show_negative_values():
    f = sl.Field("+0x0", 0, 2, "s")
    assert sl.show(0xFFFE, f).startswith("-2 ")


def test_log_round_trips_through_a_file(tmp_path):
    regions = sl.parse_regions("x 80100000 8")
    mem = bytearray(0x800000)
    put(mem, 0x80100000, 5, 6)
    frames = {3: sl.capture(bytes(mem), regions)}
    sl.write(tmp_path / "log.json", regions, frames)
    back_regions, back = sl.read(tmp_path / "log.json")
    assert back == frames and back_regions[0].to_json() == regions[0].to_json()
    (tmp_path / "bad.json").write_text("{}")
    with pytest.raises(NetworkError, match="not a state log"):
        sl.read(tmp_path / "bad.json")


def test_points_start_after_the_save_is_read():
    chosen = state_check.points(6000)
    assert chosen[0] == 600 and chosen[-1] <= 6000 and len(chosen) == state_check.FRAMES and chosen == sorted(set(chosen))


def test_summary_is_what_the_porting_tab_gets(tmp_path):
    assert state_check.summary(tmp_path) is None
    regions = sl.parse_regions("x 80100000 4")
    result = sl.diff(regions, {5: {"x.+0x0": 1}}, {5: {"x.+0x0": 2}})
    path = state_check.results_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"at": 1.0, "settings": {}, "result": result}))
    s = state_check.summary(tmp_path)
    assert s["sentence"] == "Frame 5: x.+0x0 (0x80100000) is 1 on the console and 2 in the port"
    assert (s["frames"], s["differing_frames"], s["differences"]) == (1, 1, 1)


def test_region_descriptions_propagate_through_parse_diff_log_and_summary(tmp_path):
    descs = state_check.SymbolDescriptions([
        {"name": "gPlayer", "address": 0x80200000, "size": 0x20, "description": "Active player state"},
        {"name": "gScore", "address": 0x80100000, "size": 0x8, "description": "Current\nscore"},
    ])
    regions = sl.parse_regions(
        "player gPlayer 0x10 2\nscore 80100000 8\nunnamed 80300000 4",
        {"gPlayer": 0x80200000}.get,
        describe_for=descs.get,
    )
    assert [r.description for r in regions] == ["Active player state", "Current score", ""]
    sl.write(tmp_path / "log.json", regions, {1: {"player[0].+0x0": 1}})
    back_regions, _ = sl.read(tmp_path / "log.json")
    assert [r.description for r in back_regions] == ["Active player state", "Current score", ""]
    assert "description" not in back_regions[2].to_json()

    result = sl.diff(
        regions,
        {10: {"player[0].+0x0": 1, "score.+0x0": 2, "unnamed.+0x0": 3}},
        {10: {"player[0].+0x0": 9, "score.+0x0": 8, "unnamed.+0x0": 7}},
    )
    assert result["first"]["description"] == "Active player state"
    assert result["list"][1]["description"] == "Current score"
    assert "description" not in result["list"][2]
    assert result["by_region"]["player"]["description"] == "Active player state"
    assert result["by_region"]["score"]["description"] == "Current score"
    assert "description" not in result["by_region"]["unnamed"]
    assert sl.describe(result["first"]) == (
        "Frame 10: player[0].+0x0 (0x80200000 — Active player state) is 1 on the console and 9 in the port"
    )

    # Saved results without descriptions are enriched when summary() receives current symbol descriptions
    plain_regions = sl.parse_regions("score 80100000 8")
    plain_result = sl.diff(plain_regions, {5: {"score.+0x4": 1}}, {5: {"score.+0x4": 2}})
    path = state_check.results_file(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": 1.0, "settings": {}, "result": plain_result}))
    enriched = state_check.summary(tmp_path, descriptions=descs)
    assert enriched["first"]["description"] == "Current score"
    assert enriched["list"][0]["description"] == "Current score"
    assert enriched["by_region"]["score"]["description"] == "Current score"
    assert "Current score" in enriched["sentence"]
