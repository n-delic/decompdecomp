"""References retain the owner of overlapping ROM banks."""

import json

from decompnet.app.engine import scoped_xrefs
from decompnet.rom import match


def test_shared_slot_keeps_calls_in_their_bank():
    segments = [dict(name='a', rom_start=0x100, rom_end=0x200, vram=0x80001000, exclusive_ram_id='slot'),
                dict(name='b', rom_start=0x200, rom_end=0x300, vram=0x80001000, exclusive_ram_id='slot'),
                dict(name='a_tail', rom_start=0x300, rom_end=0x400, vram=0x80001200, exclusive_ram_id='slot')]
    def row(name, addr, rom, targets=()):
        return dict(name=name, vram=addr, rom_offset=rom, size=8,
                    relocs=json.dumps([[0, match.R_MIPS_26, t] for t in targets]))
    a = row('a', 0x80001000, 0x100)
    b = row('b', 0x80001000, 0x200, [0x80003000])
    tail = row('a_tail', 0x80001200, 0x300, [0x80001000])
    resident = row('resident', 0x80002000, 0x500, [0x80001000])
    target = row('shared', 0x80003000, 0x600)
    rows = [a, b, tail, resident, target]
    x = scoped_xrefs.build(segments, rows, a)
    assert not x['calls'].get(a['vram'])
    assert x['called_by'][a['vram']] == {tail['vram']}
    assert (resident['vram'], a['vram']) in x['ambiguous']
    assert x['names'][a['vram']] == 'a'
    x = scoped_xrefs.build(segments, rows, b)
    assert x['calls'][b['vram']] == {target['vram']}
    assert not x['called_by'].get(b['vram'])
    assert x['names'][b['vram']] == 'b'


def test_network_index_and_labels_are_scoped(tmp_path):
    from decompnet.app.engine import RomNetwork

    root = tmp_path/'game'
    root.mkdir()
    net = RomNetwork(tmp_path/'app.db', tmp_path)
    segments = [dict(name='a', rom_start=0x100, rom_end=0x200, vram=0x80001000, exclusive_ram_id='slot'),
                dict(name='b', rom_start=0x200, rom_end=0x300, vram=0x80001000, exclusive_ram_id='slot')]
    cfg = dict(kind='rom', platform='n64', big_endian=True, segments=segments,
               rom=dict(file='game.z64', sha1='test'))
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,arch,config) VALUES(?,?,?,?,?)',
                         ('game','Game',str(root),'mips',json.dumps(cfg))).lastrowid
        for name, addr, offset, relocs in [('a',0x80001000,0x100,[]),
                                          ('b',0x80001000,0x200,[[0,match.R_MIPS_26,0x80003000]]),
                                          ('resident',0x80002000,0x500,[[0,match.R_MIPS_26,0x80001000]]),
                                          ('shared',0x80003000,0x600,[])]:
            db.execute('INSERT INTO functions(project_id,name,unit,vram,rom_offset,size,n_insns,target,relocs,status) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (pid,name,name,addr,offset,8,2,bytes(8),json.dumps(relocs),'open'))
    proj = net.project_row('game')
    a = net._function('a','game')
    b = net._function('b','game')
    resident = net._function('resident','game')
    assert not net.xrefs(proj,a)['calls'].get(a['vram'])
    assert net.xrefs(proj,b)['calls'][b['vram']] == {0x80003000}
    assert net.xref_label(proj,resident,0x80001000) == '0x80001000 (ambiguous overlay)'
    from decompnet.app.call_evidence import _caller_rows
    assert _caller_rows(net, proj, a) == ([], 0)
    assert not net.xrefs(proj,a)['calls'].get(a['vram'])  # cached bank stays separate
