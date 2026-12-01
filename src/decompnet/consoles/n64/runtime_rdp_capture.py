"""Replay captured graphics tasks to inspect their actual RDP texture loads."""
import os
import shutil
import subprocess
from pathlib import Path

from ... import limits
from ...port import frame_compare


def capture(paths, work, *, check=lambda: None, log=lambda _: None):
    """Return (original RDRAM, RDP commands) for bounded submitted tasks."""
    cc = shutil.which('cc') or shutil.which('clang') or shutil.which('gcc')
    if not cc:
        log('Texture command observation needs a C compiler; other assets remain available.')
        return []
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    source, program = work/'frame.c', work/'frame_task'
    source.write_text(frame_compare.HARNESS, encoding='utf-8')
    try:
        subprocess.run(limits.capped([cc, '-O2', '-o', str(program), str(source), str(frame_compare.RENDER), '-lm']),
                       check=True, timeout=60, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        log('Could not build the texture command observer; other assets remain available.')
        return []
    captures = []
    for index, path in enumerate(paths):
        check()
        path = Path(path)
        if (not path.is_file() or not 0 < path.stat().st_size <= frame_compare.RAM
                or not path.with_name(path.name+'.task').is_file()):
            continue
        prepared = frame_compare.with_task(path, work)
        if prepared is None:
            continue
        dump, task = prepared
        out = work/f'capture-{index}'
        out.mkdir(exist_ok=True)
        commands = out/'000001.cmds'
        commands.unlink(missing_ok=True)
        env = {**os.environ, 'PORT_RDPDUMP': str(out), 'PORT_RDPDUMP_TASKS': '1'}
        try:
            result = subprocess.run(limits.capped([str(program), str(dump), f'{task:x}']), env=env,
                                    timeout=30, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and commands.is_file() and 0 < commands.stat().st_size <= 16*1024*1024:
            captures.append((path.read_bytes(), commands.read_bytes()))
    return captures
