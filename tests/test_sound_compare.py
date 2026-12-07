"""Check sound (port/sound_compare.py, app/sound_check.py): two sound logs compared window by window. Synthetic PCM
stands in for the emulator's and the port's logs."""
from __future__ import annotations

import math
import random
from array import array

import pytest

from decompnet.app import sound_check
from decompnet.port import sound_compare as sc

RATE = 32000


def tone(seconds: float, hz: float = 440.0, amp: float = 8000.0, rate: int = RATE) -> array:
    n = int(seconds * rate)
    out = array("h")
    for i in range(n):
        v = int(amp * math.sin(2 * math.pi * hz * i / rate))
        out.extend((v, v))
    return out


def noise(seconds: float, amp: float = 6000.0, seed: int = 1, rate: int = RATE) -> array:
    rng = random.Random(seed)
    out = array("h")
    for _ in range(int(seconds * rate)):
        v = int(rng.uniform(-amp, amp))
        out.extend((v, v))
    return out


def silence(seconds: float, rate: int = RATE) -> array:
    return array("h", bytes(4 * int(seconds * rate)))


def side(*parts: array, rate: int = RATE) -> sc.Track:
    pcm = array("h")
    for p in parts:
        pcm.extend(p)
    return sc.Track(rate, pcm, {rate: len(pcm) // 2})


def kinds(result: dict) -> set[str]:
    return {d["kind"] for d in result["list"]}


def test_identical_sound_matches():
    t = side(tone(1.0), silence(0.5), tone(1.0, 880))
    result = sc.compare(t, side(tone(1.0), silence(0.5), tone(1.0, 880)))
    assert result["first"] is None and result["differences"] == 0
    assert result["sounding"] == result["same"] == 8


def test_a_silent_port_is_missing_sound_from_the_first_window():
    result = sc.compare(side(silence(1.0), tone(2.0)), side(silence(1.0), tone(1.0), silence(1.0)))
    first = result["first"]
    assert first["kind"] == "missing" and first["at"] == pytest.approx(2.0)
    assert "port is silent" in sc.describe(first)
    assert result["by_kind"]["missing"]["count"] == 4


def test_sound_where_the_console_is_silent_is_extra():
    result = sc.compare(side(tone(1.0), silence(1.0)), side(tone(1.0), tone(1.0)))
    assert result["first"]["kind"] == "extra" and result["first"]["at"] == pytest.approx(1.0)


def test_loudness_clipping_and_spectrum_are_told_apart():
    loud = sc.compare(side(tone(1.0, amp=4000)), side(tone(1.0, amp=12000)))
    assert kinds(loud) == {"loudness"}
    clipped = sc.compare(side(tone(1.0, amp=20000)), side(tone(1.0, amp=60000 // 2)))
    assert clipped["first"]["kind"] in ("clipping", "loudness")
    hard = array("h", [32767 if v > 0 else -32767 for v in tone(1.0, amp=20000)])
    assert sc.compare(side(tone(1.0, amp=20000)), side(hard))["first"]["kind"] in ("clipping", "loudness")
    pitch = sc.compare(side(tone(1.0, 220)), side(tone(1.0, 2200)))
    assert kinds(pitch) == {"spectrum"}


def test_two_noises_with_other_samples_sound_alike():
    result = sc.compare(side(noise(1.0, seed=1)), side(noise(1.0, seed=2)))
    assert result["first"] is None


def test_a_later_start_is_lined_up_and_still_reported():
    console = side(silence(0.5), tone(2.0))
    port = side(silence(1.0), tone(2.0))
    result = sc.compare(console, port)
    assert result["first"]["kind"] == "late" and result["onset"]["applied"]
    assert result["onset"]["offset"] == pytest.approx(0.5, abs=0.05)
    assert result["differing_windows"] == 0  # compared from where each starts
    apart = sc.compare(side(silence(0.5), tone(4.0)), side(silence(3.5), tone(2.0)))
    assert not apart["onset"]["applied"] and apart["first"]["kind"] == "late"
    unaligned = sc.compare(console, port, align=False)
    assert "missing" in kinds(unaligned)


def test_a_small_start_offset_is_not_a_difference():
    result = sc.compare(side(silence(0.5), tone(1.0)), side(silence(0.54), tone(1.0)))
    assert result["first"] is None


def test_another_sample_rate_is_reported():
    console = side(tone(1.0))
    port = side(tone(1.0, rate=22050), rate=22050)
    result = sc.compare(console, port)
    assert any(d["kind"] == "rate" for d in result["list"])
    assert result["rates"] == {"console": [RATE], "port": [22050]}


def test_a_rate_a_rounding_apart_is_the_same_rate():
    """The console's audio interface divides the video clock by an integer (22050 asked, 22049 played); the port plays 22050."""
    assert sc.same_rates([22049], [22050]) and sc.same_rates([22050], [22050])
    assert not sc.same_rates([22050], [16000]) and not sc.same_rates([22050], [22050, 16000])
    console, port = side(tone(1.0), rate=22049), side(tone(1.0), rate=22050)
    assert not any(d["kind"] == "rate" for d in sc.compare(console, port)["list"])


def test_timeline_places_buffers_at_their_retrace_and_queues_the_rest():
    half = tone(0.5)
    buffers = [sc.Buffer(0, RATE, half), sc.Buffer(10, RATE, half), sc.Buffer(60, RATE, half), sc.Buffer(61, RATE, half)]
    track = sc.timeline(buffers, 60)
    # the second queues at 10/60 s but the first plays until 0.5 s: it follows it; the third waits for its retrace
    assert track.seconds == pytest.approx(2.0, abs=0.01)
    assert sc.onset(track) == 0.0
    until = sc.timeline(buffers, 60, until=0.9)
    assert until.seconds == pytest.approx(1.0, abs=0.01)


def test_a_buffer_at_another_rate_is_resampled_to_the_main_one():
    buffers = [sc.Buffer(0, RATE, tone(1.0)), sc.Buffer(60, 16000, tone(0.5, rate=16000))]
    track = sc.timeline(buffers, 60)
    assert track.rate == RATE and track.seconds == pytest.approx(1.5, abs=0.01)
    assert set(track.rates) == {RATE, 16000}


def test_logs_round_trip_and_survive_a_cut(tmp_path):
    buffers = [sc.Buffer(5, RATE, tone(0.1)), sc.Buffer(9, RATE, tone(0.1, 880))]
    path = tmp_path / "a.snd"
    sc.write_log(path, buffers)
    back = sc.read_log(path)
    assert [(b.vi, b.hz, list(b.pcm)) for b in back] == [(b.vi, b.hz, list(b.pcm)) for b in buffers]
    path.write_bytes(path.read_bytes()[:-10])
    assert len(sc.read_log(path)) == 1
    assert sc.read_log(tmp_path / "missing.snd") == []


def test_write_wav_holds_the_window(tmp_path):
    import wave
    track = side(tone(2.0))
    sc.write_wav(tmp_path / "w.wav", track, 0.5, 1.0)
    with wave.open(str(tmp_path / "w.wav")) as f:
        assert f.getframerate() == RATE and f.getnchannels() == 2 and f.getnframes() == RATE // 2


def test_summary_names_clips_and_refuses_other_paths(tmp_path):
    import json
    result = sc.compare(side(tone(1.0), tone(1.0)), side(tone(1.0), silence(1.0)))
    out = sound_check.folder(tmp_path)
    out.mkdir(parents=True)
    (out / "clip_4_console.wav").write_bytes(b"RIFF")
    sound_check.results_file(tmp_path).write_text(json.dumps({"at": 1, "settings": {}, "clips": {"4": {}}, "result": result}))
    summary = sound_check.summary(tmp_path)
    assert summary["first"]["kind"] == "missing" and summary["sentence"].startswith("At 1.00 s")
    assert summary["list"][0]["clip"] == "4" and summary["list"][1]["clip"] is None
    assert sound_check.clip_path(tmp_path, "4", "console") is not None
    assert sound_check.clip_path(tmp_path, "4", "../port") is None
    assert sound_check.clip_path(tmp_path, "../4", "console") is None
    assert sound_check.summary(tmp_path / "nothing") is None
