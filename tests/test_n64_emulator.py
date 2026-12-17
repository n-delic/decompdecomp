"""The reversing emulator (consoles/n64/emulator): its pinned build, the frontend's report, RDRAM comparisons, and
a real run on the user's own ROM when the tool is installed and DECOMP_TEST_N64_ROM names one (CI has neither)."""
import os
import stat
import sys
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.consoles.n64 import emulator


def test_the_emulator_is_pinned_and_built_from_source():
    tc = toolchains.get("mupenre")
    assert tc.build == "mupenre" and "cmake" in tc.requires and tc.binary_name == "mupenre-frontend"
    intos = [p["into"] for p in tc.parts]
    assert intos == ["source/core", "source/core/libRetroReversing", "source/rsp-hle", "source/sdl2", "source/libpng"]
    for part in tc.parts:
        assert len(part["sha256"]) == 64 and part["file"].startswith("mupenre-")
        assert "windows-x86_64" not in part["platforms"]  # the frontend uses dlopen: Linux and macOS only
    for name in ("frontend.c", "input.c", "video.c"):
        assert (emulator.HERE / name).is_file()


def test_the_core_is_built_with_the_flags_gcc_13_needs(tmp_path, monkeypatch):
    """#6716: GCC 13 failed on the pinned core (a header without <stdint.h>, tentative definitions under the default
    -fno-common). The fixes go in CPPFLAGS, which the core's Makefile never sets: CFLAGS on the command line would
    replace the Makefile's own."""
    from types import SimpleNamespace

    source = tmp_path / 'dest' / 'source'
    core = source / 'core'
    unix = core / 'projects' / 'unix'
    rsp = source / 'rsp-hle' / 'projects' / 'unix'
    for folder in (unix, rsp, core / 'src' / 'api', core / 'data'):
        folder.mkdir(parents=True)
    (unix / f'libmupen64plus.{emulator.SO}.2').touch()
    (rsp / f'mupen64plus-rsp-hle.{emulator.SO}').touch()
    (core / 'data' / 'mupen64plus.ini').touch()
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout='-lSDL2', stderr='')

    monkeypatch.setattr(emulator.shutil, 'which', lambda name: f'/usr/bin/{name}')
    monkeypatch.setattr(emulator.subprocess, 'run', run)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    monkeypatch.setattr(emulator, '_programs', lambda dest, run=None: None)
    emulator.build(tmp_path / 'dest', Path('/usr/bin/cmake'), log=lambda _: None)
    makes = [argv for argv in calls if argv[0] == 'make']
    assert len(makes) == 2  # the core, then the RSP
    core_make = makes[0]
    assert 'CPPFLAGS=-fcommon -include stdint.h' in core_make
    assert not any(a.startswith(('CFLAGS=', 'CXXFLAGS=', 'OPTFLAGS=')) for a in core_make)


@pytest.mark.parametrize('missing', ['mupenre-frontend', 'input', 'video', 'audio'])
def test_current_repairs_a_missing_program_even_with_a_matching_stamp(tmp_path, monkeypatch, missing):
    (tmp_path / 'include').mkdir()
    (tmp_path / 'include' / 'm64p_types.h').touch()
    (tmp_path / 'programs.sha256').write_text(emulator._stamp())
    (tmp_path / 'mupen64plus.ini').write_text('database')
    programs = ['mupenre-frontend', *(f'{name}.{emulator.SO}' for name in ('input', 'video', 'audio'))]
    missing = missing if missing == 'mupenre-frontend' else f'{missing}.{emulator.SO}'
    for name in programs:
        if name != missing:
            (tmp_path / name).touch()
    builds = []
    def build(folder):
        builds.append(folder)
        (folder / missing).touch()
    monkeypatch.setattr(emulator, '_programs', build)
    assert emulator.current(tmp_path, log=lambda _: None) == tmp_path
    assert builds == [tmp_path]
    assert emulator.current(tmp_path, log=lambda _: None) == tmp_path
    assert builds == [tmp_path]


def test_missing_database_is_restored_only_from_a_verified_pinned_archive(tmp_path, monkeypatch):
    import hashlib
    import io
    import tarfile
    from types import SimpleNamespace

    downloads = tmp_path / '.downloads'
    downloads.mkdir()
    archive = downloads / 'core.tar.gz'
    content = b'[EXAMPLE]\nSaveType=EEPROM 16KB\n'
    with tarfile.open(archive, 'w:gz') as out:
        item = tarfile.TarInfo('core/data/mupen64plus.ini')
        item.size = len(content)
        out.addfile(item, io.BytesIO(content))
    part = {'into': 'source/core', 'file': archive.name, 'subdir': 'core', 'url': 'https://example.invalid/core',
            'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
    monkeypatch.setattr(toolchains, 'root', lambda: tmp_path)
    monkeypatch.setattr(toolchains, 'get', lambda _: SimpleNamespace(parts_for=lambda: [part]))
    monkeypatch.setenv('DECOMP_AUTO_TOOLS', 'off')
    folder = tmp_path / 'mupenre'
    folder.mkdir()
    emulator._database(folder)
    assert (folder / 'mupen64plus.ini').read_bytes() == content
    (folder / 'mupen64plus.ini').unlink()
    original = archive.read_bytes()
    archive.write_bytes(b'corrupt')
    with pytest.raises(emulator.EmulatorError, match='pinned ROM database'):
        emulator._database(folder)
    assert not (folder / 'mupen64plus.ini').exists()
    monkeypatch.setenv('DECOMP_AUTO_TOOLS', 'on')
    monkeypatch.setattr(toolchains, '_download', lambda url, dest, log: dest.write_bytes(b'wrong'))
    with pytest.raises(emulator.EmulatorError, match='checksum'):
        emulator._database(folder)
    assert not (folder / 'mupen64plus.ini').exists()
    monkeypatch.setattr(toolchains, '_download', lambda url, dest, log: dest.write_bytes(original))
    emulator._database(folder)
    assert (folder / 'mupen64plus.ini').read_bytes() == content


def test_the_frontends_report_is_read():
    log = ("core: Unable to open rom database file '(null)'.\n"
           "watch 2452 8002DC78 8002DB3C 00000001 00000000 802A4594 00000003 802A4594\n"
           "break 2452 8002E148 80023100 800B3418 802C88EC 800B3450 801C16C0 00000000 00000800 10001C1C 802C7EC0 00000000\n"
           "dumped 2500 /tmp/a b/vi2500.bin\n"
           "framedump 900 /tmp/a b/frame900.bin\n"
           "viframedump 1500 /tmp/a b/vi-task.bin\n"
           "stopped 2525\n")
    run = emulator.parse(log)
    assert run.vis == 2525 and run.dumps == {2500: emulator.Path("/tmp/a b/vi2500.bin")}
    assert run.frame_dumps == {900: emulator.Path("/tmp/a b/frame900.bin")}
    assert run.vi_frame_dumps == {1500: emulator.Path("/tmp/a b/vi-task.bin")}
    watch, brk = run.hits
    assert (watch.kind, watch.vi, watch.pc, watch.ra, watch.v0, watch.words) == ("watch", 2452, 0x8002DC78, 0x8002DB3C,
                                                                                0x802A4594, ())
    assert brk.kind == "break" and brk.args[0] == 0x800B3418 and brk.words == (0x800, 0x10001C1C, 0x802C7EC0, 0)
    assert run.errors == ["core: Unable to open rom database file '(null)'."]


def test_differences_group_nearby_words_at_console_addresses():
    a = bytearray(0x1000)
    b = bytearray(a)
    b[0x100:0x104] = b"\x3f\x80\x00\x00"
    b[0x108:0x10C] = b"\x00\x00\x00\x01"  # within 16 bytes: the same range
    b[0x800:0x804] = b"\xbf\x80\x00\x00"
    assert emulator.differences(bytes(a), bytes(b), 0x80000000, 0x80001000) == [
        (0x80000100, 0x8000010C, 2), (0x80000800, 0x80000804, 1)]
    assert emulator.differences(bytes(a), bytes(b), 0x80000400, 0x80001000) == [(0x80000800, 0x80000804, 1)]
    assert emulator.word(bytes(b), 0x80000800) == 0xBF800000


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
def test_a_run_hands_the_frontend_its_requests_and_keeps_a_cut_short_report(tmp_path, monkeypatch):
    """A stand-in frontend: what the runner passes in, and a run cut short by its timeout (a game that never starts
    its video interface counts no VIs) still returns the hits reported until then."""
    script = tmp_path / "mupenre-frontend"
    script.write_text("#!/bin/sh\n"
                      'echo "args $# $5" >&2\n'
                      'echo "env $EMU_VIS $EMU_WATCH $EMU_BREAK $EMU_DUMP $EMU_8MB" >&2\n'
                      'echo "data $EMU_DATA" >&2\n'
                      'echo "frames $EMU_FRAME_DUMP $EMU_INPUT_CLOCK" >&2\n'
                      'echo "pak $EMU_MEMPAK" >&2\n'
                      'echo "vi-frames $EMU_VI_FRAME_DUMP" >&2\n'
                      'echo "break 0 80000400 0 0 0 0 0 0 1 2 3 4" >&2\n'
                      'if [ "$EMU_VIS" = 9 ]; then sleep 30; fi\n'
                      'echo "stopped $EMU_VIS" >&2\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path)
    monkeypatch.setattr(emulator, "current", lambda folder, log=print: folder)  # never a real install from a test
    monkeypatch.setenv('EMU_DATA', str(tmp_path / 'ambient'))
    rom = tmp_path / "game.z64"
    rom.write_bytes(bytes(64))
    seen = []
    real = emulator.parse
    monkeypatch.setattr(emulator, "parse", lambda log: (seen.append(log), real(log))[1])
    run = emulator.run(rom, 3, watches=[(0x802A45C8, 4)], breaks=[0x8002E148], dumps={2: tmp_path / "d.bin"},
                       expansion_pak=True, timeout=20)
    assert f'data {tmp_path.resolve()}' in seen[-1]
    assert f'data {tmp_path / "ambient"}' not in seen[-1]
    assert run.vis == 3 and not run.timed_out and run.hits[0].pc == 0x80000400
    assert f"args 5 {rom}" in seen[-1]
    assert f"env 3 2A45C8:4 8002E148 2:{tmp_path / 'd.bin'} 1" in seen[-1]  # watches physical, breaks virtual
    frames = emulator.run(rom, 3, frame_dumps={900: tmp_path / "f.bin"}, input_clock="frames", timeout=20)
    assert not frames.timed_out
    assert f"frames 900:{tmp_path / 'f.bin'} frames" in seen[-1]  # the game's 900th frame, input timed in frames
    emulator.run(rom, 3, vi_frame_dumps={2: tmp_path / "vi.bin"}, timeout=20)
    assert f"vi-frames 2:{tmp_path / 'vi.bin'}" in seen[-1]
    monkeypatch.setenv("EMU_VI_FRAME_DUMP", "ambient")
    monkeypatch.setenv("EMU_MEMPAK", "ambient")
    emulator.run(rom, 3, controller_pak=True, timeout=20)
    assert "pak 1" in seen[-1]
    emulator.run(rom, 3, timeout=20)
    assert "pak " in seen[-1] and "pak ambient" not in seen[-1]
    assert "vi-frames ambient" not in seen[-1]
    cut = emulator.run(rom, 9, timeout=2)
    assert cut.timed_out and cut.vis == 0 and cut.hits[0].words == (1, 2, 3, 4)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
def test_a_run_can_log_its_sound(tmp_path, monkeypatch):
    """Check sound: `audio_log` attaches the audio plugin (a sixth argument after the program's name) and names its log file."""
    script = tmp_path / "mupenre-frontend"
    script.write_text('#!/bin/sh\necho "args $# ${6##*/} $EMU_AUDIO_LOG" >&2\necho "stopped 1" >&2\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path)
    monkeypatch.setattr(emulator, "current", lambda folder, log=print: folder)
    rom = tmp_path / "game.z64"
    rom.write_bytes(bytes(64))
    seen = []
    real = emulator.parse
    monkeypatch.setattr(emulator, "parse", lambda log: (seen.append(log), real(log))[1])
    emulator.run(rom, 1, audio_log=tmp_path / "sound.snd", timeout=20)
    assert f"args 6 audio.{emulator.SO} {tmp_path / 'sound.snd'}" in seen[-1]
    emulator.run(rom, 1, timeout=20)
    assert "args 5" in seen[-1]


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
@pytest.mark.parametrize('signal_name,crashed', [('SEGV', True), ('TERM', False)])
def test_a_signalled_frontend_distinguishes_a_crash_from_termination(tmp_path, monkeypatch, signal_name, crashed):
    script = tmp_path / 'mupenre-frontend'
    script.write_text(f'#!/bin/sh\nkill -{signal_name} $$\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    rom = tmp_path/'game.z64'
    rom.write_bytes(bytes(64))
    with pytest.raises(emulator.EmulatorError, match='signal') as caught:
        emulator.run(rom, 3, timeout=20)
    assert isinstance(caught.value, emulator.EmulatorCrashError) == crashed


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
def test_a_run_keeps_its_saves_out_of_the_users_home_unless_given_a_folder(tmp_path, monkeypatch):
    """The core's own save folder is in the user's home and outlives a run, so one run's EEPROM changed the next."""
    script = tmp_path / "mupenre-frontend"
    script.write_text("#!/bin/sh\n"
                      f'echo "$EMU_SAVES" >> "{tmp_path / 'folders'}"\n'
                      f'ls "$EMU_SAVES" >> "{tmp_path / 'found'}"\n'
                      'echo data > "$EMU_SAVES/game.eep"\n'
                      'echo "stopped $EMU_VIS" >&2\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path)
    monkeypatch.setattr(emulator, "current", lambda folder, log=print: folder)
    monkeypatch.setenv("EMU_SAVES", str(tmp_path / "ambient"))
    rom = tmp_path / "game.z64"
    rom.write_bytes(bytes(64))
    for _ in range(2):
        emulator.run(rom, 3, timeout=20)
    first, second = (tmp_path / "folders").read_text().splitlines()
    assert first != second and str(tmp_path / "ambient") not in (first, second)
    assert not os.path.exists(first) and not os.path.exists(second)  # nothing is left behind
    assert (tmp_path / "found").read_text() == ""  # and each run started without a save
    mine = tmp_path / "mine"  # (made when it isn't there)
    for _ in range(2):
        assert emulator.main([str(rom), "--vis", "3", "--saves", str(mine)]) == 0
    assert (tmp_path / "folders").read_text().splitlines()[2:] == [str(mine.resolve())] * 2
    assert (tmp_path / "found").read_text() == "game.eep\n"  # the second found the first's save
    assert (mine / "game.eep").is_file()


ROM = os.environ.get("DECOMP_TEST_N64_ROM", "")


@pytest.mark.skipif(toolchains.installed("mupenre") is None or not os.path.isfile(ROM),
                    reason="needs the mupenre tool and DECOMP_TEST_N64_ROM set to your own N64 ROM")
def test_your_rom_runs_the_same_twice_and_stops_at_its_entry_point(tmp_path):
    entry = int.from_bytes(open(ROM, "rb").read(12)[8:12], "big")
    first = emulator.run(ROM, 60, dumps={60: tmp_path / "a.bin"}, timeout=300)
    again = emulator.run(ROM, 60, dumps={60: tmp_path / "b.bin"}, timeout=300)
    assert first.vis == again.vis == 60
    a, b = (tmp_path / "a.bin").read_bytes(), (tmp_path / "b.bin").read_bytes()
    assert len(a) == 4 << 20 and a == b, "the same run every time (no randomised interrupts)"
    hit = emulator.run(ROM, 2, breaks=[entry], max_hits=1, timeout=300).hits
    assert hit and hit[0].kind == "break" and hit[0].pc == entry


def test_a_runs_output_stays_bounded_and_a_stuck_emulator_is_named():
    # A homemade ROM the core can't run printed "core: not compiled exception" 800,000 times a second, all kept in
    # memory: 1.4 GB a minute, and a test worker that imported it grew to 15 GB.
    from decompnet.consoles.n64.emulator import _Output, parse
    now = [0.0]
    out = _Output(clock=lambda: now[0])
    out.add("core: Unable to open rom database\n")
    for _ in range(_Output.STUCK - 2):
        out.add("core: not compiled exception\n")
    assert out.stuck is None
    out.add("watch 3 80001000 80002000 0 0 0 0 0 1\n")  # (report lines are always kept)
    for _ in range(_Output.STUCK):
        out.add("core: not compiled exception\n")
    assert out.stuck == "core: not compiled exception"
    text = out.text()
    assert len(text) < 1000 and "more times" in text
    assert len(parse(text).hits) == 1

    # A warning printed once a frame repeats as often, but over minutes: not stuck, and still bounded.
    slow = _Output(clock=lambda: now[0])
    for _ in range(3 * _Output.STUCK):
        now[0] += 1 / 60
        slow.add("core: a once-a-frame warning\n")
    assert slow.stuck is None and len(slow.text()) < 200

    noisy = _Output(clock=lambda: now[0])
    for index in range(100_000):
        noisy.add(f"core: distinct message {index}\n")
    noisy.add("stopped 30\n")
    assert len(noisy.text()) < _Output.NOISE + 1000 and parse(noisy.text()).vis == 30


def test_ensure_builds_the_missing_emulator_once_and_retries_a_failure_later(tmp_path, monkeypatch):
    """An import that finds the emulator missing builds it (as objdiff-cli is), so a computer that never built it
    doesn't import worse (loaded_code skipped running the game); a failed build isn't retried per import."""
    from decompnet import toolchains

    monkeypatch.setenv("DECOMP_AUTO_TOOLS", "on")
    monkeypatch.setattr(emulator, "_auto", {"lock": emulator.threading.Lock(), "failed": 0.0})
    state = {"built": False, "calls": 0, "fail": True}
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path if state["built"] else None)

    def fake_ensure(tid, log=print):
        state["calls"] += 1
        if state["fail"]:
            raise toolchains.ToolchainError("no compiler")
        state["built"] = True
    monkeypatch.setattr(toolchains, "ensure", fake_ensure)
    lines = []
    assert emulator.ensure(lines.append) is None and state["calls"] == 1
    assert any("could not be built" in line for line in lines)
    assert emulator.ensure(lines.append) is None and state["calls"] == 1  # not again at once
    state["fail"] = False
    emulator._auto["failed"] = 0.0
    assert emulator.ensure(lines.append) == tmp_path and emulator.ensure(lines.append) == tmp_path
    assert state["calls"] == 2
    monkeypatch.setenv("DECOMP_AUTO_TOOLS", "off")
    state["built"] = False
    assert emulator.ensure(lines.append) is None and state["calls"] == 2


@pytest.mark.skipif(sys.platform == 'win32', reason='the test frontend uses a Unix socket')
def test_streamed_calls_deliver_exact_snapshots_without_files(tmp_path, monkeypatch):
    script = tmp_path / 'mupenre-frontend'
    script.write_text(f'''#!{sys.executable}
import os, socket, struct, sys
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect(os.environ['EMU_CALL_SOCKET'])
for index in range(2):
    regs = [0]*32
    regs[2] = 0x80002000 + 4*index
    sock.sendall(struct.pack('=35I', 0x80001004, 100+index, 4 << 20, *regs))
    sock.sendall(bytes([index+1]) * (4 << 20))
    assert sock.recv(4) == bytes(4)
sock.close()
print('stopped 101', file=sys.stderr)
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    rom = tmp_path / 'game.z64'; rom.write_bytes(bytes(64))
    received = []
    def on_call(pc, vi, registers, ram):
        received.append((pc, vi, registers[2], len(ram), ram[0], ram[-1]))
    run = emulator.run(rom, 101, breaks=[0x80001004], on_call=on_call, timeout=20)
    assert run.vis == 101 and not run.timed_out
    assert received == [(0x80001004, 100, 0x80002000, 4 << 20, 1, 1),
                        (0x80001004, 101, 0x80002004, 4 << 20, 2, 2)]
    assert not list(tmp_path.glob('*.rdram'))


@pytest.mark.skipif(sys.platform == 'win32', reason='the test frontend uses a Unix socket')
def test_streamed_call_callback_error_stops_the_emulator(tmp_path, monkeypatch):
    script = tmp_path / 'mupenre-frontend'
    script.write_text(f'''#!{sys.executable}
import os, socket, struct
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect(os.environ['EMU_CALL_SOCKET'])
sock.sendall(struct.pack('=35I', 0x80001004, 100, 4 << 20, *([0]*32)))
sock.sendall(bytes(4 << 20))
sock.recv(4)
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    rom = tmp_path / 'game.z64'; rom.write_bytes(bytes(64))
    def broken(*args):
        raise ValueError('bad captured state')
    with pytest.raises(emulator.EmulatorError, match='bad captured state'):
        emulator.run(rom, 101, breaks=[0x80001004], on_call=broken, timeout=20)


@pytest.mark.skipif(sys.platform == 'win32', reason='the test frontend uses a Unix socket')
def test_stopping_a_streamed_observation_ends_the_waiting_frontend(tmp_path, monkeypatch):
    import threading

    script = tmp_path / 'mupenre-frontend'
    script.write_text(f'''#!{sys.executable}
import os, socket, struct, time
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect(os.environ['EMU_CALL_SOCKET'])
sock.sendall(struct.pack('=35I', 0x80001004, 100, 4 << 20, *([0]*32)))
sock.sendall(bytes(4 << 20))
sock.recv(4)
time.sleep(30)
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    rom = tmp_path / 'game.z64'; rom.write_bytes(bytes(64))
    stopped = threading.Event()
    with pytest.raises(emulator.EmulatorError, match='Stopped'):
        emulator.run(rom, 101, breaks=[0x80001004], on_call=lambda *args: stopped.set(),
                     stop=stopped.is_set, timeout=20)


@pytest.mark.skipif(sys.platform == 'win32', reason='the test frontend is a shell script')
def test_call_progress_failure_ends_the_frontend(tmp_path, monkeypatch):
    script = tmp_path / 'mupenre-frontend'
    script.write_text('#!/bin/sh\necho "call-progress 120" >&2\nexec sleep 30\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    rom = tmp_path / 'game.z64'; rom.write_bytes(bytes(64))
    def broken(_):
        raise RuntimeError('progress failed')
    with pytest.raises(emulator.EmulatorError, match='progress failed'):
        emulator.run(rom, 300, breaks=[0x80001004], on_call=lambda *args: None,
                     on_call_progress=broken, timeout=20)


@pytest.mark.skipif(sys.platform == 'win32', reason='the test frontend uses a Unix socket')
def test_stream_timeout_is_not_reported_as_corrupt_snapshot(tmp_path, monkeypatch):
    script = tmp_path / 'mupenre-frontend'
    script.write_text(f'''#!{sys.executable}
import os, socket, struct, time
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect(os.environ['EMU_CALL_SOCKET'])
print('call-progress 120', file=__import__('sys').stderr, flush=True)
sock.sendall(struct.pack('=35I', 0x80001004, 100, 4 << 20, *([0]*32)))
sock.sendall(bytes(1024))
time.sleep(30)
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    monkeypatch.setattr(emulator, 'current', lambda folder, log=print: folder)
    monkeypatch.setattr(emulator.limits, 'capped', lambda argv: argv)
    rom = tmp_path / 'game.z64'; rom.write_bytes(bytes(64))
    run = emulator.run(rom, 101, breaks=[0x80001004], on_call=lambda *args: None, timeout=1)
    assert run.timed_out and run.vis == 120


def test_the_suite_never_runs_the_installed_emulator_and_the_switch_can_be_lifted(monkeypatch):
    from decompnet import toolchains
    assert os.environ.get("DECOMP_EMULATOR") == "0" or os.environ.get("DECOMP_TEST_N64_ROM")
    monkeypatch.setattr(toolchains, "installed", lambda tid: True)
    monkeypatch.setattr(toolchains, "path", lambda tid: Path("/emulator"))
    monkeypatch.setenv("DECOMP_EMULATOR", "0")
    assert emulator.installed() is None
    monkeypatch.delenv("DECOMP_EMULATOR")
    assert emulator.installed() == Path("/emulator")


def _code(base: int, words: list[int], size: int = 0x2000) -> bytes:
    """RDRAM with `words` at `base` (a kseg0 address) and nops elsewhere."""
    ram = bytearray(size)
    for i, w in enumerate(words):
        ram[(base & 0x1FFFFFFF) + i * 4:(base & 0x1FFFFFFF) + i * 4 + 4] = w.to_bytes(4, "big")
    return bytes(ram)


def _jal(target: int) -> int:
    return 0x0C000000 | (target >> 2 & 0x03FFFFFF)


JR_RA, NOP = 0x03E00008, 0
ADDIU_SP = 0x27BDFFE8


def test_the_idle_threads_guRandom_call_is_found_and_the_games_own_calls_are_not():
    random_at = 0x80001800
    idle = 0x80000400
    code = [
        ADDIU_SP,                # idle thread: prologue
        _jal(random_at), NOP,    # loop: guRandom(); (the call is at idle + 4)
        0x1000FFFD, NOP,         # b loop (-3 words: back to the jal's address - 4... target idle+4), nop
    ]
    # beq $0,$0,-3 from idle + 12 goes to idle + 12 + 4 - 12 = idle + 4: the jal
    game = 0x80000800
    elsewhere = [ADDIU_SP, _jal(random_at), NOP, 0x3C020001, JR_RA, NOP]  # a function that calls it and returns
    ram = bytearray(_code(idle, code))
    ram[0x800:0x800 + len(elsewhere) * 4] = b"".join(w.to_bytes(4, "big") for w in elsewhere)
    assert emulator.find_idle_random_calls(bytes(ram), random_at) == [idle + 4]
    assert emulator.idle_random_patches(bytes(ram), random_at) == {idle + 4: 0}
    assert game not in emulator.find_idle_random_calls(bytes(ram), random_at)


def test_a_loop_that_makes_other_calls_or_can_exit_is_not_the_idle_loop():
    random_at, other = 0x80001800, 0x80001900
    busy = [ADDIU_SP, _jal(random_at), NOP, _jal(other), NOP, 0x1000FFFB, NOP]  # beq $0,$0 back to the jal, two calls
    assert emulator.find_idle_random_calls(_code(0x80000400, busy), random_at) == []
    exits = [ADDIU_SP, _jal(random_at), NOP, 0x14400004, NOP]  # bne: the loop can leave
    assert emulator.find_idle_random_calls(_code(0x80000400, exits), random_at) == []
    assert emulator.find_idle_random_calls(_code(0x80000400, [ADDIU_SP, NOP]), random_at) == []
    spin_j = [_jal(random_at), NOP, 0x08000000 | (0x80000400 >> 2 & 0x03FFFFFF), NOP]  # j back to the call
    assert emulator.find_idle_random_calls(_code(0x80000400, spin_j), random_at) == [0x80000400]


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
def test_patches_reach_the_frontend_and_are_cleared_when_not_asked(tmp_path, monkeypatch):
    script = tmp_path / "mupenre-frontend"
    script.write_text('#!/bin/sh\necho "patch $EMU_PATCH" >&2\necho "stopped $EMU_VIS" >&2\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path)
    monkeypatch.setattr(emulator, "current", lambda folder, log=print: folder)
    monkeypatch.setenv("EMU_PATCH", "ambient")
    rom = tmp_path / "game.z64"
    rom.write_bytes(bytes(64))
    seen = []
    real = emulator.parse
    monkeypatch.setattr(emulator, "parse", lambda log: (seen.append(log), real(log))[1])
    emulator.run(rom, 3, patches={0x80000404: 0, 0x80000200: 0x1000FFFF}, timeout=20)
    assert "patch 80000200:1000FFFF,80000404:0" in seen[-1]
    emulator.run(rom, 3, timeout=20)
    assert "patch \n" in seen[-1] + "\n" and "ambient" not in seen[-1]


def test_the_frontend_patches_code_with_the_pure_interpreter():
    source = (Path(emulator.__file__).parent / "frontend.c").read_text()
    assert "EMU_PATCH" in source and 'debugger || getenv("EMU_PATCH") ? 0 : 1' in source
