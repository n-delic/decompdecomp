"""The opt-in launcher owns just its temporary compiler workspace."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / 'tools' / 'decomp-ramdisk.sh'


@pytest.mark.parametrize(('exit_status', 'terminate'), [(0, False), (7, False), (143, True)])
def test_compiler_ramdisk_lifetime(tmp_path, exit_status, terminate):
    if sys.platform == 'darwin':
        if not shutil.which('diskutil'):
            pytest.skip('diskutil is required')
    elif sys.platform == 'linux':
        filesystem = subprocess.run(['stat', '-f', '-c', '%T', '/dev/shm'], capture_output=True, text=True)
        if filesystem.stdout.strip() != 'tmpfs':
            pytest.skip('/dev/shm is not tmpfs')
    else:
        pytest.skip('RAM scratch is supported on macOS and Linux')
    home = tmp_path / 'project-data'
    home.mkdir()
    saved = home / 'saved-work'
    saved.write_text('keep')
    uv = tmp_path / 'uv'
    uv.write_text('''#!/bin/sh
set -eu
[ "$*" = "run decomp --port 6498" ]
[ "$DECOMP_HOME" = "$EXPECTED_HOME" ]
[ "$(pwd)" = "$EXPECTED_CHECKOUT" ]
[ -d "$DECOMP_COMPILER_TMPDIR" ]
if [ "$(uname -s)" = Darwin ]; then
    [ -f "$DECOMP_COMPILER_TMPDIR/../.fseventsd/no_log" ]
fi
if [ "$HOLD_UV" = 1 ]; then
    trap 'exit 0' TERM
fi
touch "$DECOMP_COMPILER_TMPDIR/compiler-output"
printf '%s\n' "$DECOMP_COMPILER_TMPDIR" > "$RECORD.tmp"
mv "$RECORD.tmp" "$RECORD"
if [ "$HOLD_UV" = 1 ]; then
    while :; do sleep 0.1; done
fi
exit "$UV_STATUS"
''')
    uv.chmod(0o700)
    record = tmp_path / 'scratch-path'
    env = dict(os.environ, PATH=f'{tmp_path}{os.pathsep}{os.environ["PATH"]}',
               DECOMP_HOME=str(home), EXPECTED_HOME=str(home), EXPECTED_CHECKOUT=str(LAUNCHER.parents[1]),
               RECORD=str(record), HOLD_UV=str(int(terminate)), UV_STATUS=str(exit_status))
    with subprocess.Popen([str(LAUNCHER), '--port', '6498'], cwd=tmp_path, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        try:
            if terminate:
                deadline = time.monotonic() + 30
                while not record.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)
            output, _ = proc.communicate(timeout=35)
        finally:
            if proc.poll() is None:
                proc.terminate()
    assert proc.returncode == exit_status, output
    assert record.is_file(), output
    scratch = Path(record.read_text().strip())
    if sys.platform == 'darwin':
        assert scratch.parent.parent == Path('/Volumes')
        assert not scratch.parent.exists()
    else:
        assert scratch.parent == Path('/dev/shm')
    assert not scratch.exists()
    assert saved.read_text() == 'keep'
