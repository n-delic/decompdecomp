"""libgcc's 64-bit division helpers are SDK code: told by their body and exactly their relocations."""
import hashlib
import json

import pytest

from decompnet import consoles
from decompnet.app import sdk_assembly as app_sdk
from decompnet.consoles.n64 import sdk_assembly


def _body(name='__udivdi3'):
    """Synthetic bytes in the shape of one table entry: no game or SDK bytes are stored in the repository."""
    digest, (_, size, _, offsets) = next((d, v) for d, v in sdk_assembly.LIBGCC.items() if v[0] == name)
    words = [0x00000000] * (size // 4)
    for at in offsets:
        words[at // 4] = 0x08000000  # j; the pair words are filled below
    return size, offsets, words


def _forge(monkeypatch, name='__udivdi3', symbol=0x80123450, jump_base=0x100):
    size, offsets, words = _body(name)
    relocs = []
    pairs = {(offsets[1], offsets[2]), (offsets[5], offsets[6]), (offsets[10], offsets[11])}
    his = {a for a, _ in pairs}
    los = {b for _, b in pairs}
    for at in offsets:
        if at in his:
            words[at // 4], kind = 0x3C010000, 5
        elif at in los:
            words[at // 4], kind = 0x90220000, 6
        else:
            words[at // 4], kind = 0x08000000 | (jump_base + at) >> 2, 4
        relocs.append([at, kind, symbol])
    masked = [w & (0xFC000000 if w >> 26 == 2 else 0xFFFF0000) if r[0] == at else w
              for at, w in ((i * 4, w) for i, w in enumerate(words)) for r in [next((r for r in relocs if r[0] == at), [None])]]
    code = b''.join(w.to_bytes(4, 'big') for w in words)
    digest = hashlib.sha256(b''.join(w.to_bytes(4, 'big') for w in masked)).hexdigest()
    return code, relocs, digest, size, offsets


def test_libgcc_table_is_complete_and_consistent():
    names = {}
    for digest, (name, size, build, offsets) in sdk_assembly.LIBGCC.items():
        assert len(digest) == 64 and len(offsets) == 14 and all(0 <= at < size and at % 4 == 0 for at in offsets)
        assert size in sdk_assembly.SIZES
        names.setdefault(build, set()).add(name)
    assert names == {b: {'__divdi3', '__moddi3', '__udivdi3', '__umoddi3'} for b in ('libgcc build A', 'libgcc build B')}


@pytest.mark.parametrize('name', ['__divdi3', '__moddi3', '__udivdi3', '__umoddi3'])
def test_relocated_body_with_its_exact_relocations_is_identified(monkeypatch, name):
    code, relocs, digest, size, offsets = _forge(monkeypatch, name)
    table = dict(sdk_assembly.LIBGCC)
    table[digest] = (name, size, 'test', offsets)
    monkeypatch.setattr(sdk_assembly, 'LIBGCC', table)
    found = sdk_assembly.identify_libgcc(code, relocs)
    assert found and found['name'] == name and found['from_c'] and found['corpus'] == 'libgcc C runtime'
    # a missing, extra or moved relocation, a pair on two symbols, or a jump out of the function: no identity
    assert sdk_assembly.identify_libgcc(code, relocs[:-1]) is None
    assert sdk_assembly.identify_libgcc(code, relocs + [[size - 4, 4, 0]]) is None
    split = [list(r) for r in relocs]
    split[1][2] ^= 0x10
    assert sdk_assembly.identify_libgcc(code, split) is None
    far = bytearray(code)
    far[offsets[0]:offsets[0] + 4] = (0x08000000 | 0x3FFFFFF).to_bytes(4, 'big')
    assert sdk_assembly.identify_libgcc(bytes(far), relocs) is None
    assert sdk_assembly.identify_libgcc(code[:-4], relocs) is None
    changed = bytearray(code)
    changed[8:12] = b'\x00\x00\x00\x01'
    assert sdk_assembly.identify_libgcc(bytes(changed), relocs) is None
    assert sdk_assembly.identify_libgcc(code, relocs, big_endian=False) is None


def test_unrelocated_or_unknown_bodies_are_not_identified():
    assert sdk_assembly.identify_libgcc(bytes(1412), []) is None
    assert sdk_assembly.identify(bytes(1412)) is None


def test_known_proof_classifies_a_libgcc_helper_as_sdk(monkeypatch):
    code, relocs, digest, size, offsets = _forge(monkeypatch, '__umoddi3')
    monkeypatch.setitem(sdk_assembly.LIBGCC, digest, ('__umoddi3', size, 'test', offsets))
    console = consoles.get('n64')
    proj = {'config': json.dumps({'platform': 'n64', 'compiler': {'toolchain': 'gcc', 'flags': ''}})}
    fn = {'name': 'func_80001000', 'vram': 0x80001000, 'rom_offset': 0x1000, 'size': size, 'target': code,
          'relocs': json.dumps(relocs)}
    proof = app_sdk.known_proof(console, proj, fn)
    assert proof and proof['kind'] == 'sdk' and proof['name'] == '__umoddi3' and proof['verified']
    meta = {}
    status, meta = app_sdk.classify_recovered(console, proj, fn, 'open', meta)
    assert status == 'asm' and meta['verified_assembly']['name'] == '__umoddi3'
    # the library setting that excludes SDK C from matching also governs the compiler runtime
    off = {'config': json.dumps({'platform': 'n64', 'compiler': {'toolchain': 'gcc', 'flags': ''}, app_sdk.SETTING: False})}
    assert app_sdk.known_proof(console, off, fn) is None
    assert app_sdk.known_proof(console, proj, {**fn, 'relocs': '[]'}) is None


def test_real_project_helpers_are_identified():
    """Against a real N64 project's database (opened read-only): DECOMP_LIBGCC_DB=<project>.sqlite3."""
    import os
    import sqlite3

    path = os.environ.get('DECOMP_LIBGCC_DB')
    if not path:
        pytest.skip('set DECOMP_LIBGCC_DB to a project database that links libgcc')
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    sizes = {size for _, size, _, _ in sdk_assembly.LIBGCC.values()}
    rows = db.execute(f'SELECT name,size,target,relocs FROM functions WHERE size IN ({",".join("?" * len(sizes))})',
                      tuple(sizes)).fetchall()
    found = {name: sdk_assembly.identify_libgcc(bytes(target), json.loads(relocs))
             for name, _, target, relocs in rows if target and relocs}
    assert any(found.values()), 'no libgcc helper in this project'
    for name, identity in found.items():
        if identity and not name.startswith('func_'):
            assert identity['name'] == name


def test_the_handwritten_udivdi3_dispatcher_is_told_by_where_it_jumps():
    def forge(by_32, by_64):
        words = [0x14C00003, 0, 0x08000000 | by_32 >> 2, 0, 0x08000000 | by_64 >> 2, 0]
        return b''.join(w.to_bytes(4, 'big') for w in words), [[8, 4, by_32], [16, 4, by_64]]

    code, relocs = forge(0x000527B4, 0x000526B8)
    found = sdk_assembly.identify_libgcc(code, relocs)
    assert found and found['name'] == '__udivdi3' and not found.get('from_c')
    assert 24 in sdk_assembly.SIZES
    assert sdk_assembly.identify_libgcc(*forge(0x000526B8, 0x000527B4)) is None  # the same shape going elsewhere
    assert sdk_assembly.identify_libgcc(code, relocs[:1]) is None


@pytest.mark.parametrize('size,jump', [(252, 140), (200, 144)])
def test_the_udivdi3_bodies_are_identified_wherever_they_are_linked(monkeypatch, size, jump):
    words = [0] * (size // 4)
    words[jump // 4] = 0x08000000
    digest = hashlib.sha256(b''.join(w.to_bytes(4, 'big') for w in words)).hexdigest()
    monkeypatch.setattr(sdk_assembly, 'KMC_UDIVDI3', {digest: ('body', size, (jump,))})
    words[jump // 4] |= 0x1234
    code = b''.join(w.to_bytes(4, 'big') for w in words)
    assert sdk_assembly.identify_libgcc(code, [[jump, 4, 0]])['name'] == 'body'
    assert sdk_assembly.identify_libgcc(code, [[jump, 4, 0], [0, 4, 0]]) is None
