"""Install the original MIPSpro frontend and select its local Apple Silicon companion."""

import hashlib
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from ... import limits, toolchains

FRONTEND = 'usr/lib/DCC/edgcpfe'
SHA256 = '459cc16e72de63fb17137cd7dc02f4bc211044e40e0956a92e81eeda47e1d9a3'
RUNTIME = 'tools/ido-static-recomp/build/mipspro721'


def extract(root: Path) -> None:
    """Validate both the image entry and the extracted executable before publishing it."""
    name = FRONTEND
    record = next((line for line in (root / 'c++_fe.idb').read_text(encoding='latin1').splitlines()
                   if len(line.split()) > 4 and line.split()[0] == 'f' and line.split()[4] == name), None)
    if record is None:
        raise ValueError('The IRIX image does not contain the MIPSpro frontend.')
    size = re.search(r'\bsize\((\d+)\)', record)
    compressed = re.search(r'\bcmpsize\((\d+)\)', record)
    if not size or not compressed:
        raise ValueError('The MIPSpro frontend image has an invalid size record.')
    expected, count = int(size[1]), int(compressed[1])
    image = (root / 'c++_fe.sw').read_bytes()
    marker = b'\0' + bytes([len(name)]) + name.encode()
    offset = image.find(marker)
    if offset < 0:
        raise ValueError('The MIPSpro frontend is missing from the IRIX image.')
    blob = image[offset + len(marker):offset + len(marker) + (count or expected)]
    if count:
        blob = subprocess.run(limits.capped(['gzip', '-dc']), input=blob, capture_output=True, check=True,
                              timeout=60).stdout
    if len(blob) != expected or hashlib.sha256(blob).hexdigest() != SHA256:
        raise ValueError('The extracted MIPSpro frontend did not match its pinned checksum.')
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(blob)
    target.chmod(0o755)


# ncc721.sh sends Ucode to stdout and supplies the symbol table and optional template
# information paths as flags. Buffer stdout so QEMU can retry with a clean output stream.
_DISPATCH = r'''if [ "$#" -lt 4 ] || [ "$1" != -silent ] || [ "$2" != -L ] ||
   [ "$4" != "$3/usr/lib/DCC/edgcpfe" ]; then
    exec "$runtime/usr/bin/qemu-irix" "$@"
fi
shift 4
symbols=
templates=
for arg; do
    case "$arg" in
        -ZS*) symbols=${arg#-ZS} ;;
        -YO*) templates=${arg#-YO} ;;
    esac
done
if [ -n "$symbols" ] && [ -n "$templates" ] &&
   output=$(mktemp "$symbols.native.XXXXXX"); then
    trap 'rm -f "$output"' EXIT
    if ( "$native" "$@" ) > "$output" 2>/dev/null &&
       [ -s "$output" ] && [ -s "$symbols" ]; then
        cat "$output"
        exit $?
    fi
    rm -f "$output" "$symbols" "$templates"
fi
exec "$runtime/usr/bin/qemu-irix" -silent -L "$runtime" "$runtime/usr/lib/DCC/edgcpfe" "$@"
'''


def build_env(root: Path, env: dict[str, str]) -> dict[str, str]:
    """Point the launcher at a private runtime view for app builds, keeping its original QEMU command."""
    if (sys.platform != 'darwin' or platform.machine() != 'arm64'
            or env.get('MIPSPRO721_FORCE_QEMU') == '1'
            or any(name in env for name in ('MIPSPRO721_ROOT', 'MIPSPRO721_NATIVE'))
            or not (root / 'tools/ncc721.sh').is_file()
            or not (root / 'tools/fetch-mipspro721.sh').is_file()):
        return {}
    runtime = root / RUNTIME
    original = runtime / FRONTEND
    native = toolchains.data_dir() / 'native-companions/mipspro-7.2.1/edgcpfe-native'
    if not native.is_file() or not os.access(native, os.X_OK):
        return {}
    try:
        with original.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != SHA256:
                return {}
        overlay = root / '.decomp-wtf/mipspro721-native'
        frontend = overlay / FRONTEND
        frontend.parent.mkdir(parents=True, exist_ok=True)
        try:
            frontend.symlink_to(original)
        except FileExistsError:
            if not frontend.is_symlink() or frontend.readlink() != original:
                return {}
        dispatch = overlay / 'usr/bin/qemu-irix'
        dispatch.parent.mkdir(parents=True, exist_ok=True)
        script = (f'#!/bin/sh\nruntime={shlex.quote(str(runtime))}\n'
                  f'native={shlex.quote(str(native))}\n{_DISPATCH}')
        if not os.access(dispatch, os.X_OK) or dispatch.read_text(encoding='utf-8') != script:
            with tempfile.TemporaryDirectory(dir=dispatch.parent) as tmp:
                candidate = Path(tmp) / dispatch.name
                candidate.write_text(script, encoding='utf-8')
                candidate.chmod(0o755)
                candidate.replace(dispatch)
    except (OSError, UnicodeError):
        return {}
    return {'MIPSPRO721_ROOT': str(overlay)}
