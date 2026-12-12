import hashlib
import os
import subprocess
from types import SimpleNamespace

import pytest

from decompnet import toolchains
from decompnet.consoles.n64 import buildtools, sgi_frontend


def test_frontend_is_pinned_and_requires_consent():
    tc = toolchains.get('mipspro-7.2.1-cxx')
    assert tc.proprietary
    assert tc.build == 'sgi-inst-frontend'
    assert len(tc.parts) == 2 and all(len(part['sha256']) == 64 for part in tc.parts)


def test_inst_image_rejects_wrong_executable(tmp_path):
    name = 'usr/lib/DCC/edgcpfe'
    (tmp_path / 'c++_fe.idb').write_text(f'f a b c {name} size(4) cmpsize(0)\n')
    (tmp_path / 'c++_fe.sw').write_bytes(b'\0' + bytes([len(name)]) + name.encode() + b'bad!')
    with pytest.raises(ValueError, match='checksum'):
        sgi_frontend.extract(tmp_path)
    assert not (tmp_path / name).exists()


def test_installed_frontend_is_supplied_without_overwriting(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    (project / 'tools').mkdir(parents=True)
    (project / 'tools/fetch-mipspro721.sh').touch()
    pack = tmp_path / 'pack'
    source = pack / 'usr/lib/DCC/edgcpfe'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'compiler')
    monkeypatch.setattr(buildtools.toolchains, 'installed', lambda tid: {'id': tid})
    monkeypatch.setattr(buildtools.toolchains, 'require', lambda tid: pack)
    buildtools._provide_mipspro_frontend(SimpleNamespace(root=project))
    target = project / 'tools/ido-static-recomp/build/mipspro721/usr/lib/DCC/edgcpfe'
    assert target.is_symlink() and hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(b'compiler').digest()
    target.unlink()
    target.write_bytes(b'owned')
    buildtools._provide_mipspro_frontend(SimpleNamespace(root=project))
    assert target.read_bytes() == b'owned'


@pytest.mark.skipif(os.name == 'nt', reason='requires the POSIX project launcher')
@pytest.mark.parametrize('result', ['native', 'failed', 'missing-symbols'])
def test_native_dispatch_preserves_qemu_fallback(tmp_path, monkeypatch, result):
    project = tmp_path / 'project with spaces'
    runtime = project / sgi_frontend.RUNTIME
    original = runtime / sgi_frontend.FRONTEND
    original.parent.mkdir(parents=True)
    original.write_bytes(b'original frontend')
    tools = project / 'tools'
    (tools / 'ncc721.sh').touch()
    (tools / 'fetch-mipspro721.sh').touch()
    native = tmp_path / 'native-companions/mipspro-7.2.1/edgcpfe-native'
    native.parent.mkdir(parents=True)
    native.write_text(
        '#!/bin/sh\n'
        'printf native > "$TRACE"\n'
        'printf native-ucode\n'
        '[ "$RESULT" = missing-symbols ] && exit 0\n'
        'printf native-symbols > "${1#-ZS}"\n'
        'printf native-templates > "${2#-YO}"\n'
        '[ "$RESULT" = native ]\n'
    )
    native.chmod(0o755)
    qemu = runtime / 'usr/bin/qemu-irix'
    qemu.parent.mkdir(parents=True)
    qemu.write_text(
        '#!/bin/sh\n'
        '[ "$1" = -silent ] && [ "$2" = -L ] && [ "$4" = "$3/usr/lib/DCC/edgcpfe" ] || exit 2\n'
        '[ ! -e "${5#-ZS}" ] && [ ! -e "${6#-YO}" ] || exit 3\n'
        'printf qemu >> "$TRACE"\n'
        'printf qemu-ucode\n'
        'printf qemu-symbols > "${5#-ZS}"\n'
    )
    qemu.chmod(0o755)
    monkeypatch.setattr(sgi_frontend.sys, 'platform', 'darwin')
    monkeypatch.setattr(sgi_frontend.platform, 'machine', lambda: 'arm64')
    monkeypatch.setattr(sgi_frontend.toolchains, 'data_dir', lambda: tmp_path)
    monkeypatch.setattr(sgi_frontend, 'SHA256', hashlib.sha256(original.read_bytes()).hexdigest())
    assert sgi_frontend.build_env(project, {'MIPSPRO721_FORCE_QEMU': '1'}) == {}
    env = sgi_frontend.build_env(project, {})
    overlay = env['MIPSPRO721_ROOT']
    symbols = tmp_path / 'symbol table'
    templates = tmp_path / 'templates'
    trace = tmp_path / 'trace'
    cp = subprocess.run(
        [f'{overlay}/usr/bin/qemu-irix', '-silent', '-L', overlay, f'{overlay}/{sgi_frontend.FRONTEND}',
         f'-ZS{symbols}', f'-YO{templates}'],
        env={**os.environ, 'RESULT': result, 'TRACE': str(trace)}, capture_output=True, check=True,
    )
    selected = 'native' if result == 'native' else 'qemu'
    assert cp.stdout == f'{selected}-ucode'.encode()
    assert symbols.read_text() == f'{selected}-symbols'
    assert trace.read_text() == ('native' if result == 'native' else 'nativeqemu')
    assert not list(tmp_path.glob('symbol table.native.*'))
    assert qemu.is_file() and not qemu.is_symlink()
    assert (tools / 'ncc721.sh').read_bytes() == b''
    original.write_bytes(b'different frontend')
    assert sgi_frontend.build_env(project, {}) == {}
