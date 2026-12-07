"""The port's sound against the console's: the first moment and the kind of difference. (Check sound; docs/PORTING.md)

Both sides log every buffer the game hands the audio interface, with the retrace it was queued at: the emulator's audio
plugin (consoles/n64/emulator/audio.c, EMU_AUDIO_LOG) and the port's host (port_wasm/audio.c, PORT_AUDIO_LOG). A log is
records of three little-endian words (retrace, sample rate, byte count) and that many bytes of 16-bit stereo. This module
reads two logs, lays each out on a timeline (a buffer sounds when it was queued, or after the one before it if that is
still playing, so a game that starved its audio leaves silence where it did), lines the two up by where the sound first
starts, and compares them window by window (a quarter second): loudness, silence against sound, spectrum (the shape of
the energy across ten bands, so two noises that differ in their samples but sound alike agree), clipping, and the sample
rate. A run is not bit-exact (the mixing differs by a rounding, the timing by a retrace), which is why nothing here compares
samples. Standard library only: no ROM, emulator or project."""
from __future__ import annotations

import cmath
import math
import struct
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

WINDOW = 0.25  # seconds compared at a time
SILENCE = 30.0  # RMS (of 32768) under which a window is silent: about -60 dBFS
LOUDNESS_DB = 3.0  # difference in loudness that counts as another sound
SIMILARITY = 0.85  # least cosine of the two spectra of windows that both sound
CLIP = 32700  # a sample this loud is clipped
CLIP_SHARE = 0.01  # share of a window's samples clipping on one side and (a tenth of it) not on the other
ONSET_BLOCK = 0.05
ONSET_TOLERANCE = 0.1  # seconds the two sides may start apart before that is a difference (six retraces)
ALIGN_MAX = 2.0  # starts further apart than this are reported, not lined up
FRAME = 256  # points of each spectrum
BANDS = 10  # log-spaced from 60 Hz to 3.6 kHz
SHOWN = 400  # windows a result lists (the rest are counted)
CLIPS = 30  # listening clips written, for the first differences
CLIP_PAD = 0.5  # seconds before and after a difference in its clip

KINDS = {
    "missing": "the console plays sound where the port is silent",
    "extra": "the port plays sound where the console is silent",
    "loudness": "the same sound at another loudness",
    "spectrum": "another sound: the energy sits in other frequencies",
    "clipping": "clipping on one side only",
    "late": "the port's sound starts later than the console's",
    "early": "the port's sound starts earlier than the console's",
    "rate": "another sample rate",
}


@dataclass
class Buffer:
    vi: int
    hz: int
    pcm: array  # interleaved left, right (16-bit)


@dataclass
class Track:
    """One side's sound on a timeline: interleaved 16-bit stereo at `rate`."""
    rate: int
    pcm: array
    rates: dict  # sample rate -> samples played at it

    @property
    def seconds(self) -> float:
        return len(self.pcm) / 2 / self.rate if self.rate else 0.0


def read_log(path: Path) -> list[Buffer]:
    """Every whole buffer of a sound log (a run stopped in the middle of one keeps the ones before it)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return []
    out: list[Buffer] = []
    at = 0
    while at + 12 <= len(data):
        vi, hz, size = struct.unpack_from("<III", data, at)
        size -= size % 4
        if size > 1 << 20 or at + 12 + size > len(data):
            break
        pcm = array("h")
        pcm.frombytes(data[at + 12:at + 12 + size])
        out.append(Buffer(vi, hz, pcm))
        at += 12 + size
    return out


def write_log(path: Path, buffers: list[Buffer]) -> None:
    """A sound log (what the two writers produce): tests make theirs with it."""
    with open(path, "wb") as f:
        for b in buffers:
            f.write(struct.pack("<III", b.vi, b.hz, len(b.pcm) * 2))
            f.write(b.pcm.tobytes())


def timeline(buffers: list[Buffer], vi_hz: int = 60, until: float | None = None) -> Track:
    """The buffers laid out in time: each starts when its retrace came, or when the buffer before it ends. The track's rate
    is the one most samples were played at; a buffer at another rate is resampled to it (nearest sample)."""
    rates: dict[int, int] = {}
    for b in buffers:
        if b.hz:
            rates[b.hz] = rates.get(b.hz, 0) + len(b.pcm) // 2
    rate = max(rates, key=rates.get) if rates else 0
    pcm = array("h")
    if not rate:
        return Track(0, pcm, rates)
    for b in buffers:
        if not b.hz or not b.pcm:
            continue
        start = int(b.vi / vi_hz * rate)
        if until is not None and start / rate >= until:
            break
        have = len(pcm) // 2
        if start > have:
            pcm.extend(array("h", bytes(4 * (start - have))))
        samples = b.pcm
        if b.hz != rate:
            frames = len(samples) // 2
            n = max(int(frames * rate / b.hz), 1)
            samples = array("h", [samples[2 * min(int(i * b.hz / rate), frames - 1) + c] for i in range(n) for c in (0, 1)])
        pcm.extend(samples)
    return Track(rate, pcm, rates)


def shifted(track: Track, seconds: float) -> Track:
    """The track started `seconds` later (negative: earlier, the first of it cut off)."""
    n = int(round(seconds * track.rate)) * 2
    pcm = array("h", bytes(2 * n)) + track.pcm if n >= 0 else track.pcm[-n:]
    return Track(track.rate, pcm, track.rates)


def _mono(pcm: array, a: int, b: int) -> list[int]:
    s = pcm[2 * a:2 * b]
    return [(x + y) >> 1 for x, y in zip(s[0::2], s[1::2])]


def _rms(x: list[int]) -> float:
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def _fft(x: list[complex]) -> list[complex]:
    n = len(x)
    x = x[:]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            x[i], x[j] = x[j], x[i]
    size = 2
    while size <= n:
        step = cmath.exp(-2j * math.pi / size)
        for start in range(0, n, size):
            w = 1 + 0j
            for k in range(start, start + size // 2):
                a, b = x[k], x[k + size // 2] * w
                x[k], x[k + size // 2] = a + b, a - b
                w *= step
        size *= 2
    return x


_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * i / FRAME) for i in range(FRAME)]


def spectrum(x: list[int], rate: int) -> list[float]:
    """The energy in each of BANDS log-spaced bands from 60 Hz to 3.6 kHz, averaged over the window's frames (Welch's
    method, after the window is averaged down to about 8 kHz). Empty for a window too short for one frame."""
    d = max(rate // 8000, 1)
    y = [sum(x[i:i + d]) / d for i in range(0, len(x) - d + 1, d)]
    low = rate / d / FRAME  # Hz per point
    edges = [60 * (3600 / 60) ** (i / BANDS) for i in range(BANDS + 1)]
    out = [0.0] * BANDS
    frames = 0
    for start in range(0, len(y) - FRAME + 1, FRAME):
        frame = y[start:start + FRAME]
        mean = sum(frame) / FRAME
        spec = _fft([(v - mean) * w for v, w in zip(frame, _HANN)])
        for k in range(1, FRAME // 2):
            f = k * low
            if f < edges[0] or f >= edges[-1]:
                continue
            band = min(int(BANDS * math.log(f / 60) / math.log(60)), BANDS - 1)
            out[band] += abs(spec[k]) ** 2
        frames += 1
    return [v / frames for v in out] if frames else []


def similarity(a: list[float], b: list[float]) -> float:
    """Cosine of the two spectra's amplitudes: 1 for the same shape at any loudness."""
    a, b = [math.sqrt(v) for v in a], [math.sqrt(v) for v in b]
    na, nb = math.sqrt(sum(v * v for v in a)), math.sqrt(sum(v * v for v in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def db(rms: float) -> float:
    return 20 * math.log10(max(rms, 1.0) / 32768)


def measure(track: Track, a: float, b: float, bands: bool = True) -> dict:
    """Loudness, clipping and (when asked) spectrum of the seconds a..b of a track."""
    i, j = int(a * track.rate), min(int(b * track.rate), len(track.pcm) // 2)
    x = _mono(track.pcm, i, j) if j > i else []
    rms = _rms(x)
    clip = sum(1 for v in track.pcm[2 * i:2 * j] if v >= CLIP or v <= -CLIP) / max(2 * (j - i), 1)
    return {"rms": rms, "db": db(rms), "clip": clip, "sound": rms >= SILENCE,
            "spectrum": spectrum(x, track.rate) if bands and rms >= SILENCE else []}


def onset(track: Track) -> float | None:
    """Seconds at which the track first sounds (in blocks of ONSET_BLOCK), None when it never does."""
    n = int(ONSET_BLOCK * track.rate)
    for i in range(0, len(track.pcm) // 2 - n + 1, n):
        if _rms(_mono(track.pcm, i, i + n)) >= SILENCE:
            return i / track.rate
    return None


def classify(c: dict, p: dict) -> tuple[str, str] | None:
    """The kind of difference between the console's window and the port's (None: the same), and it in words."""
    if c["sound"] and not p["sound"]:
        return "missing", f"the console plays at {c['db']:.0f} dBFS, the port is silent"
    if p["sound"] and not c["sound"]:
        return "extra", f"the port plays at {p['db']:.0f} dBFS, the console is silent"
    if not c["sound"]:
        return None
    if (p["clip"] >= CLIP_SHARE and c["clip"] < CLIP_SHARE / 10) or (c["clip"] >= CLIP_SHARE and p["clip"] < CLIP_SHARE / 10):
        return "clipping", f"{c['clip'] * 100:.1f}% of the console's samples clip, {p['clip'] * 100:.1f}% of the port's"
    if abs(p["db"] - c["db"]) > LOUDNESS_DB:
        return "loudness", f"{c['db']:.0f} dBFS on the console, {p['db']:.0f} dBFS in the port"
    sim = similarity(c["spectrum"], p["spectrum"]) if c["spectrum"] and p["spectrum"] else 1.0
    if sim < SIMILARITY:
        return "spectrum", f"the spectra agree only {sim * 100:.0f}% (the console's energy sits in other bands than the port's)"
    return None


def same_rates(console: list[int], port: list[int]) -> bool:
    """Whether two sides play at the same sample rates. libultra derives its rate from an integer divisor of the video clock
    (osAiSetFrequency(22050) plays at 22049 Hz on the console) and the port plays the rate it was asked for, so a rate a
    rounding apart (a thousandth) is the same rate, not a difference the check should lead with."""
    return len(console) == len(port) and all(abs(c - p) <= max(1, max(c, p) // 1000) for c, p in zip(console, port))


def compare(console: Track, port: Track, *, align: bool = True, limit: float | None = None) -> dict:
    """Compare two tracks window by window: the result is JSON (see describe, and app/sound_check.summary for how it is shown).
    `limit` ends the comparison at that many seconds (the shorter run's end). The port's track is moved to start where the
    console's does when both start within ALIGN_MAX of each other; `onset` says what was found and whether it was applied."""
    if not console.rate or not port.rate:
        raise ValueError("a side played no sound")
    differences: list[dict] = []
    c_on, p_on = onset(console), onset(port)
    info = {"console": c_on, "port": p_on, "offset": None, "applied": False}
    if c_on is not None and p_on is not None:
        offset = p_on - c_on
        info["offset"] = offset
        if align and abs(offset) <= ALIGN_MAX and abs(offset) > 1e-9:
            port = shifted(port, -offset)
            info["applied"] = True
        if abs(offset) > ONSET_TOLERANCE:
            differences.append({"at": min(c_on, p_on), "kind": "late" if offset > 0 else "early",
                                "detail": f"the port's sound starts at {p_on:.2f} s, the console's at {c_on:.2f} s"})
    end = min(console.seconds, port.seconds)
    if limit is not None:
        end = min(end, limit)
    windows = int(end / WINDOW)
    sounding = same = 0
    for w in range(windows):
        a, b = w * WINDOW, (w + 1) * WINDOW
        c = measure(console, a, b, bands=False)
        p = measure(port, a, b, bands=False)
        if not c["sound"] and not p["sound"]:
            continue
        sounding += 1
        if c["sound"] and p["sound"]:
            c["spectrum"], p["spectrum"] = (measure(console, a, b)["spectrum"], measure(port, a, b)["spectrum"])
        found = classify(c, p)
        if found is None:
            same += 1
            continue
        differences.append({"at": a, "window": w, "kind": found[0], "detail": found[1], "console_db": round(c["db"], 1),
                            "port_db": round(p["db"], 1)})
    rates = {"console": sorted(console.rates), "port": sorted(port.rates)}
    if not same_rates(rates["console"], rates["port"]):
        differences.append({"at": 0.0, "kind": "rate",
                            "detail": f"the console plays at {', '.join(map(str, rates['console']))} Hz, the port at "
                                      f"{', '.join(map(str, rates['port']))} Hz"})
    differences.sort(key=lambda d: (d["at"], d["kind"]))
    by_kind: dict[str, dict] = {}
    for d in differences:
        k = by_kind.setdefault(d["kind"], {"count": 0, "first_at": d["at"]})
        k["count"] += 1
    return {"seconds": end, "windows": windows, "sounding": sounding, "same": same, "differences": len(differences),
            "differing_windows": sum(1 for d in differences if "window" in d), "first": differences[0] if differences else None,
            "list": differences[:SHOWN], "by_kind": by_kind, "rates": rates, "onset": info}


def describe(first: dict) -> str:
    """The first difference as a sentence."""
    return f"At {first['at']:.2f} s: {KINDS.get(first['kind'], first['kind'])} ({first['detail']})."


def write_wav(path: Path, track: Track, a: float = 0.0, b: float | None = None) -> None:
    """Seconds a..b of a track as a 16-bit stereo WAV file (little-endian samples, the host's order)."""
    i = int(a * track.rate)
    j = len(track.pcm) // 2 if b is None else min(int(b * track.rate), len(track.pcm) // 2)
    pcm = track.pcm[2 * i:2 * max(j, i)]
    if pcm.itemsize != 2:
        raise ValueError("16-bit samples expected")
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        pcm = array("h", pcm)
        pcm.byteswap()
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(track.rate)
        f.writeframes(pcm.tobytes())
