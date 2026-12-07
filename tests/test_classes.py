"""C++ classes recovered from MIPS code: a constructor that stores its base's vtable and then its own, and virtual
functions that read and write fields of `this`. Hand-assembled, so no compiler is needed."""

import struct

from decompnet import classes

T0, T1, A0, V0, V1, RA = 8, 9, 4, 2, 3, 31
LO16 = classes.R_MIPS_LO16


def i(op, rs, rt, imm):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def code(*words):
    return struct.pack(f"<{len(words)}I", *words)


JR_RA, NOP = 0x03E00008, 0

CTOR, BDTOR, BGET, DDTOR, DNEW = 0x100000, 0x100100, 0x100200, 0x100300, 0x100400
BASE_VT, DERIVED_VT = 0x300000, 0x300010

FUNCTIONS = [
    # D::D(): the inlined base constructor stores B's vtable, then D's own; then this->f_04 = 0.0f, this->s_22 = 0
    (CTOR, code(i(0x0F, 0, T0, 0x30), i(0x09, T0, T0, 0x0000), i(0x2B, A0, T0, 0),
                i(0x0F, 0, T1, 0x30), i(0x09, T1, T1, 0x0010), i(0x2B, A0, T1, 0),
                i(0x39, A0, 0, 4), i(0x29, A0, 0, 0x22), JR_RA, NOP),
     [[4, LO16, BASE_VT], [16, LO16, DERIVED_VT]]),
    (BDTOR, code(JR_RA, NOP), []),
    # B::get(): return this->p_14->x (the word at +0x14 is used as an address: a pointer)
    (BGET, code(i(0x23, A0, V0, 0x14), i(0x23, V0, V1, 0), JR_RA, NOP), []),
    (DDTOR, code(JR_RA, NOP), []),
    # D::extra(): reads a float at +4 and a signed short at +0x22
    (DNEW, code(i(0x31, A0, 0, 4), i(0x21, A0, V0, 0x22), JR_RA, NOP), []),
]
DATA = {BASE_VT: struct.pack("<8I", 0, 0, BDTOR, BGET, 0, 0, DDTOR, BGET) + struct.pack("<I", DNEW)}


def read(addr, n):
    for start, blob in DATA.items():
        if start <= addr < start + len(blob):
            return blob[addr - start:addr - start + n]
    return None


def test_a_derived_class_its_base_and_their_fields():
    found = classes.recover(FUNCTIONS, read, big_endian=False)
    assert set(found.by_vtable) == {BASE_VT, DERIVED_VT}
    base, derived = found.by_vtable[BASE_VT], found.by_vtable[DERIVED_VT]
    assert base.slots == [BDTOR, BGET] and derived.slots == [DDTOR, BGET, DNEW]
    # the constructor is the derived class's (it stores the base's vtable on the way), and names its base
    assert derived.ctors == {CTOR} and not base.ctors and derived.parent == BASE_VT
    assert {o: f.ctype() for o, f in derived.fields.items()} == {4: "float", 0x14: "void *", 0x22: "s16"}
    assert {o: f.ctype() for o, f in base.fields.items()} == {0x14: "void *"}
    assert found.find(BGET) == [base, derived]

    text = classes.describe(derived, found, lambda a: f"x_{a:X}", focus=DNEW)
    assert "+0x14: void *" in text and "base class x_300000" in text
    assert "1 (+0xC): x_100200, inherited" in text and "2 (+0x10): x_100400, new ← this function" in text


def test_code_without_vtables_has_no_classes():
    assert not classes.recover([(BDTOR, code(JR_RA, NOP), [])], read, big_endian=False).by_vtable


def test_each_compilers_vtable_layout_is_read():
    """Where a vtable's functions are depends on the compiler (classes._LAYOUTS). A PSP game's GCC 3.3.3 stores the
    address of the first virtual function (the Itanium ABI), and SN's SNC keeps an entry of 8 bytes per function after
    8 bytes of zeros: read CodeWarrior's way, the first lost its two destructors and the second had no class at all."""
    store = [i(0x0F, 0, T0, 0x30), i(0x09, T0, T0, 0x0000), i(0x2B, A0, T0, 0), JR_RA, NOP]
    ctor = [(CTOR, code(*store), [[4, LO16, BASE_VT]])]
    gcc3 = {BASE_VT - 8: struct.pack("<7I", 0, 0x200000, BDTOR, DDTOR, BGET, DNEW, 0)}
    snc = {BASE_VT: struct.pack("<9I", 0, 0, 0, BDTOR, 0, BGET, 0, DNEW, 0)}
    for data, header, stride in ((gcc3, 0, 4), (snc, 12, 8)):
        def read_it(addr, n, data=data):
            return next((blob[addr - s:addr - s + n] for s, blob in data.items() if s <= addr < s + len(blob)), None)
        cls = classes.recover([*ctor, *FUNCTIONS[1:]], read_it, big_endian=False).by_vtable[BASE_VT]
        assert (cls.header, cls.stride) == (header, stride)
        assert cls.slots == ([BDTOR, DDTOR, BGET, DNEW] if stride == 4 else [BDTOR, BGET, DNEW])
        assert f"2 (+0x{header + 2 * stride:X}): " in classes.describe(cls, classes.Classes({BASE_VT: cls}), hex)


def test_rom_class_recovery_uses_the_function_bank(tmp_path):
    import json

    from decompnet.app.engine import RomNetwork

    root = tmp_path/'game'
    root.mkdir()
    image = bytearray(0x2000)
    struct.pack_into('>4I', image, 0x400, 0, 0, 0x80002000, 0x80002004)
    struct.pack_into('>3I', image, 0x410, 0, 0, 0x80001000)
    (root/'game.z64').write_bytes(image)
    net = RomNetwork(tmp_path/'app.db', tmp_path)
    segments = [dict(name='a', rom_start=0x100, rom_end=0x200, vram=0x80001000, exclusive_ram_id='slot'),
                dict(name='b', rom_start=0x200, rom_end=0x300, vram=0x80001000, exclusive_ram_id='slot'),
                dict(name='shared', rom_start=0x300, rom_end=0x400, vram=0x80002000, exclusive_ram_id=''),
                dict(name='data', rom_start=0x400, rom_end=0x2000, vram=0x80003000, exclusive_ram_id='')]
    cfg = dict(kind='rom', platform='n64', big_endian=True, segments=segments,
               rom=dict(file='game.z64', sha1='test'))
    ctor = struct.pack('>5I', i(0x0F,0,T0,0x8000), i(0x09,T0,T0,0x3000), i(0x2B,A0,T0,0), JR_RA, NOP)
    leaf = struct.pack('>2I', JR_RA, NOP)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,arch,config) VALUES(?,?,?,?,?)',
                         ('game','Game',str(root),'mips',json.dumps(cfg))).lastrowid
        for name, addr, offset, body, relocs in [
            ('ctor_a',0x80001000,0x100,ctor,[[4,LO16,0x80003000]]),
            ('leaf_b',0x80001000,0x200,leaf,[]),
            ('virtual_one',0x80002000,0x300,leaf,[]),
            ('virtual_two',0x80002004,0x304,leaf,[]),
            ('resident_ctor',0x80002010,0x310,ctor,[[4,LO16,0x80003010]]),
        ]:
            db.execute('INSERT INTO functions(project_id,name,unit,vram,rom_offset,size,n_insns,target,relocs,status) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (pid,name,name,addr,offset,len(body),len(body)//4,body,json.dumps(relocs),'open'))
    proj = net.project_row('game')
    a, b = net._function('ctor_a','game'), net._function('leaf_b','game')
    assert 0x80003000 in net.classes(proj,a).by_vtable
    assert not net.classes(proj,b).by_vtable
    assert net._class_brief(a,proj)
    assert not net._class_brief(b,proj)
    assert 0x80003000 in net.classes(proj,a).by_vtable  # distinct cached banks
    assert 'constructor' in net.get_class('game', 'ctor_a')
    assert 'No C++ classes found' in net.get_class('game', 'leaf_b')
    assert 'ask by its function name' in net.get_class('game')
    import pytest

    from decompnet.network import NetworkError
    with pytest.raises(NetworkError, match='multiple ROM banks'):
        net.get_class('game', '0x80001000')
