"""Unpublished N64 compiler builds are usable from the owner's folder without downloading or copying them."""

from pathlib import Path

import pytest

from decompnet import kits, toolchains
from decompnet.consoles.n64 import N64
from decompnet.project import compiler_config

PROFILES = ('sn-n64-281', 'sn-n64-272-0004', 'ido-5.2', 'ido-5.3-cxx', 'ido-6.0', 'mipspro-7.4.4')


@pytest.mark.parametrize('profile', PROFILES)
def test_unpublished_profile_requires_the_users_own_kit(tmp_path, monkeypatch, profile):
    monkeypatch.setenv('DECOMPNET_TOOLCHAINS', str(tmp_path / 'toolchains'))
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'linux-x86_64')
    monkeypatch.setattr(toolchains.wsl, 'wanted', lambda: False)
    kit = kits.get('own-' + profile)
    tc = toolchains.get(profile)
    assert tc.kind == 'compiler' and tc.parts == [] and not tc.supported
    assert tc.kit_only and tc.hosts == list(kit.hosts)
    assert profile not in {c.id for c in N64.compilers}
    assert kit.id in N64.kits and toolchains.get(kit.id).local

    folder = tmp_path / profile
    for rel in kit.files:
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((profile + rel).encode())
    compiler = next(c for c in kit.compilers(folder) if c.like == profile)
    assert compiler.root == folder.resolve()
    assert 'unverified' in kit.build(folder)
    assert "doesn't know" in kit.verify(folder)
    with pytest.raises(toolchains.ToolchainError, match='accept'):
        toolchains.install(kit.id, folder=folder, log=lambda *_: None)
    toolchains.install(kit.id, folder=folder, accept_license=True, log=lambda *_: None)
    assert compiler.version in {c.id for c in N64.compilers}
    assert kits.own_compiler(compiler.version) == compiler
    assert toolchains.declared_family(compiler.version) == tc.family
    assert not (tmp_path / 'toolchains' / kit.id / Path(kit.program)).exists()

    # Its free runtime tools are installed when it first compiles: no pack was installed to bring them.
    ensured = []
    monkeypatch.setattr(toolchains, 'ensure', lambda dep, log=print: ensured.append(dep))
    # Resolving the matching command keeps the user's folder as {tc}; only free runtime tools are pinned.
    monkeypatch.setattr(toolchains, 'require', lambda dep, linux=None: tmp_path / 'free-tools' / dep)
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': compiler.version}})
    assert str(folder) in ' '.join(cfg.cmd)
    assert str(folder.resolve()) in cfg.ro_paths
    assert ensured == tc.requires and ensured


def test_the_console_and_the_registry_name_the_same_kit_only_profiles():
    assert set(N64.kit_only_compilers) == {t.id for t in toolchains.registry().values() if t.kit_only} == set(PROFILES)


def _sn_kit(folder: Path, names=('CC1N64.EXE', 'CPPN64.EXE', 'ASN64.EXE'), program: bytes = b'SN') -> Path:
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_bytes(program)
    return folder


@pytest.mark.parametrize('kit_id,program', [
    ('own-sn-n64-281', b'SN'), ('own-sn-n64-272-0004', b'SN'), ('own-n64', b'2.7.2.SN32.3.7 Build 0001')])
def test_an_upper_case_sn_kit_runs_by_the_names_its_disk_has(tmp_path, monkeypatch, kit_id, program):
    """#198: a folder of CC1N64.EXE, CPPN64.EXE and ASN64.EXE was offered, and its command named cc1n64.exe, which
    isn't there on a case-sensitive disk. The spelling is checked, not whether the file opens: a Mac's disk opens
    either."""
    monkeypatch.setenv('DECOMPNET_TOOLCHAINS', str(tmp_path / 'toolchains'))
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'linux-x86_64')
    monkeypatch.setattr(toolchains.wsl, 'wanted', lambda: False)
    monkeypatch.setattr(toolchains, 'ensure', lambda dep, log=print: tmp_path / dep)
    monkeypatch.setattr(toolchains, 'require', lambda dep, linux=None: tmp_path / 'free-tools' / dep)
    folder = _sn_kit(tmp_path / 'SNKIT', program=program)
    toolchains.install(kit_id, folder=folder, accept_license=True, log=lambda *_: None)
    [own] = kits.compilers([kit_id])
    cmd = compiler_config(tmp_path, {'compiler': {'toolchain': own.version}}).cmd
    root = folder.resolve()
    for option, name in (('--cc', 'CC1N64.EXE'), ('--cpp', 'CPPN64.EXE'), ('--assembler', 'ASN64.EXE')):
        assert cmd[cmd.index(option) + 1] == f'{root}/{name}'
    assert cmd[cmd.index('--runner') + 1].endswith('/wibo')  # (only the kit's own paths are respelled)


def test_an_upper_case_copy_of_an_installed_sn64_pack_compiles_as_the_pack_does(tmp_path, monkeypatch):
    from decompnet.compiler import compile_source
    from decompnet.elfobj import extract_function

    pack = 'sn-n64-272-0001'
    if any(toolchains.installed(t) is None for t in (pack, *toolchains.get(pack).requires)):
        pytest.skip(f'needs {pack}, wibo and the PsyQ converter')
    mine = tmp_path / 'SNKIT'
    mine.mkdir()
    for name in ('cc1n64.exe', 'cppn64.exe', 'asn64.exe'):
        (mine / name.upper()).write_bytes((toolchains.require(pack) / name).read_bytes())
    [own] = kits.get('own-n64').compilers(mine)
    monkeypatch.setattr(kits, 'own_compiler', lambda cid: own if cid == own.version else None)
    body = 'int probe(int a, int b) { return a + b * 3; }'
    built = [compile_source(compiler_config(tmp_path, {'compiler': {'toolchain': t}}), '', body)
             for t in (pack, own.version)]
    assert all(r.ok for r in built), [r.log for r in built]
    assert extract_function(built[0].obj, 'probe').code == extract_function(built[1].obj, 'probe').code


def test_a_command_is_respelled_folder_by_folder_and_only_where_the_copy_has_it(tmp_path):
    (tmp_path / 'BIN').mkdir()
    (tmp_path / 'BIN' / 'EE-GCC.EXE').touch()
    assert kits.spelled(tmp_path, '{tc}/bin/ee-gcc.exe') == '{tc}/BIN/EE-GCC.EXE'
    assert kits.spelled(tmp_path, '-B{tc}/bin/ee-') == '-B{tc}/BIN/ee-'
    assert kits.spelled(tmp_path, '"$tc/bin/ee-gcc.exe" -B"$tc/"') == '"$tc/BIN/EE-GCC.EXE" -B"$tc/"'
    assert kits.spelled(tmp_path, '{tc:wibo}/bin/wibo') == '{tc:wibo}/bin/wibo'


@pytest.mark.parametrize('host', ['windows-x86_64', 'macos-arm64', 'linux-aarch64', 'linux-x86_64'])
@pytest.mark.parametrize('profile', PROFILES)
def test_a_kit_card_is_offered_only_where_its_compiler_runs(tmp_path, monkeypatch, profile, host):
    """#198: Setup said "Choose your folder" on hosts where the kit gives no compiler, then that a folder holding
    every file "doesn't look like" it."""
    monkeypatch.setenv('DECOMPNET_TOOLCHAINS', str(tmp_path / 'toolchains'))
    monkeypatch.setattr(toolchains, 'current_platform', lambda: host)
    kit = kits.get('own-' + profile)
    for rel in kit.files:
        (tmp_path / 'kit' / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / 'kit' / rel).touch()
    runs = bool(kit.compilers(tmp_path / 'kit'))
    assert runs == (host == 'linux-x86_64' or (host == 'macos-arm64' and profile.startswith('sn-')))
    assert next(r for r in toolchains.status() if r['id'] == kit.id)['supported'] == runs
    if not runs:
        with pytest.raises(toolchains.ToolchainError, match=f'runs only on .*this computer is {host}'):
            toolchains.install(kit.id, folder=tmp_path / 'kit', accept_license=True, log=lambda *_: None)


def test_an_irix_folder_whose_names_lost_their_case_is_not_offered(tmp_path, monkeypatch):
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'linux-x86_64')
    kit = kits.get('own-ido-5.2')
    for rel in kit.files:
        (tmp_path / rel.upper()).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel.upper()).touch()
    assert kit.compilers(tmp_path) == []  # (irix.py and the emulator open usr/bin/qemu-irix, usr/lib/driver...)


def test_incomplete_or_wrong_host_kit_is_not_offered(tmp_path, monkeypatch):
    kit = kits.get('own-ido-5.3-cxx')
    for rel in kit.files[:-1]:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'linux-x86_64')
    assert kit.locate(tmp_path) is None  # C++ frontend is required, not merely the C driver
    (tmp_path / kit.files[-1]).touch()
    monkeypatch.setattr(toolchains, 'current_platform', lambda: 'macos-arm64')
    assert kit.locate(tmp_path) is None  # IRIX emulator profile is Linux x86_64 only
