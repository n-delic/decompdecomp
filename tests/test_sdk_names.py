"""Automatic names share SDK identity evidence and the normal guarded rename routes."""
import json
from types import SimpleNamespace

import pytest

from decompnet.app.engine import RomNetwork
from decompnet.app.sdk_names import name_functions
from decompnet.network import NetworkError


@pytest.fixture
def sdk_case(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,big_endian,root,config) VALUES(?,?,?,?,?,?)',
                         ('demo', 'Demo', 'mips', 1, str(tmp_path), json.dumps({'kind':'rom','compiler':{'toolchain':'gcc-2.7.2-kmc','flags':['-O2']}}))).lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,size,n_insns,vram,meta) VALUES(?,?,?,?,?,?)',
                         (pid, 'func_80001000', 40, 10, 0x80001000, '{}')).lastrowid
        db.execute('INSERT INTO sdk_signatures(corpus,arch,big_endian,name,fingerprint,size) VALUES(?,?,?,?,?,?)',
                   ('Example SDK / library.a', 'mips', 1, 'sdkHelper', 'exact', 40))
    monkeypatch.setattr(net.twins, 'prints', lambda _: {fid: SimpleNamespace(key='exact',size=40,asm=False)})
    monkeypatch.setattr(net, 'symbols', lambda _: SimpleNamespace(by_name={},label=lambda address: hex(address)))
    monkeypatch.setattr(net, 'add_note', lambda *args: None)
    return net, pid, fid


@pytest.mark.parametrize('fork', [False, True])
@pytest.mark.parametrize('reject', [False, True])
def test_selected_sdk_names_use_normal_rom_or_imported_validation(sdk_case, monkeypatch, fork, reject):
    net, pid, fid = sdk_case
    monkeypatch.setattr(net, 'fork_slug', lambda _: 'demo' if fork else None)
    calls = []
    def rename(agent, slug, old, new, message):
        calls.append((old, new))
        if reject:
            raise NetworkError('matched code would change')
        with net.store.tx() as db:
            db.execute('UPDATE functions SET name=? WHERE id=?', (new, fid))
        return '✅ Renamed'
    def batch(agent, slug, pairs, message):
        assert not fork
        return rename(agent, slug, *pairs[0], message)
    monkeypatch.setattr(net, 'rename_symbol', rename)
    monkeypatch.setattr(net, 'rename_symbols', batch)
    assert name_functions(net, 'demo') == (0 if reject else 1)
    row = net.store.one('SELECT * FROM functions WHERE id=?', fid)
    assert row['status'] != 'matched'
    if reject:
        assert row['name'] == 'func_80001000' and not json.loads(row['meta']).get('naming')
    else:
        assert json.loads(row['meta'])['naming']['method'] == 'sdk_signature'
        assert json.loads(row['meta'])['naming']['source_corpora'] == ['Example SDK / library.a']
        assert name_functions(net, 'demo') == 0
    assert calls == [('func_80001000', 'sdkHelper')]


@pytest.mark.parametrize('reason', ['named','claimed','disabled','collision','ambiguous','duplicate','size','generated'])
def test_names_are_not_guessed_or_overwritten(sdk_case, monkeypatch, reason):
    net, pid, fid = sdk_case
    agent = net.local_agent('worker')[0] if reason == 'claimed' else None
    with net.store.tx() as db:
        if reason == 'named':db.execute('UPDATE functions SET name=? WHERE id=?', ('userName',fid))
        if reason == 'claimed':
            db.execute('INSERT INTO claims VALUES(?,?,?,?)', (fid,agent.id,1,99999999999))
        if reason == 'disabled':db.execute('UPDATE projects SET config=? WHERE id=?', ('{"sdk_libraries":[]}',pid))
        if reason == 'generated':db.execute('UPDATE sdk_signatures SET name=?', ('func_80002000',))
        if reason == 'builtin':db.execute('UPDATE sdk_signatures SET name=?', ('memcpy',))
        if reason == 'collision':db.execute('INSERT INTO functions(project_id,name,size) VALUES(?,?,?)', (pid,'sdkHelper',48))
        if reason == 'ambiguous':
            db.execute('INSERT INTO sdk_signatures(corpus,arch,big_endian,name,fingerprint,size) VALUES(?,?,?,?,?,?)',
                       ('Other SDK','mips',1,'differentMeaning','exact',40))
        if reason == 'size':db.execute('UPDATE sdk_signatures SET size=44')
    if reason == 'duplicate':
        prints = {fid: SimpleNamespace(key='exact',size=40,asm=False)}
        if reason == 'duplicate':prints[fid+1] = SimpleNamespace(key='exact',size=40,asm=False)
        monkeypatch.setattr(net.twins, 'prints', lambda _: prints)
    monkeypatch.setattr(net, 'rename_symbols', lambda *args: pytest.fail('unsafe rename'))
    assert name_functions(net, 'demo') == 0


def test_rejected_unchanged_sdk_names_wait_but_changed_inputs_retry(sdk_case, monkeypatch):
    net, pid, fid = sdk_case
    monkeypatch.setattr(net, 'fork_slug', lambda _: None)
    calls = []
    def reject(*args):
        calls.append(1)
        return 'Rejected: declarations conflict'
    monkeypatch.setattr(net, 'rename_symbols', reject)
    assert name_functions(net, 'demo') == name_functions(net, 'demo') == 0
    assert len(calls) == 1
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='changed declarations' WHERE id=?", (fid,))
    name_functions(net, 'demo')
    assert len(calls) == 2
    with net.store.tx() as db:
        # the indexed library changes (the built-in tables share a few functions, so they keep their own corpora)
        db.execute("UPDATE sdk_signatures SET corpus='updated library' WHERE corpus NOT LIKE 'built in /%'")
    name_functions(net, 'demo')
    assert len(calls) == 3


@pytest.mark.parametrize('fork', [False, True])
def test_exact_sdk_assembly_can_be_named_without_becoming_c_work(sdk_case, monkeypatch, fork):
    from decompnet.app.sdk_identity import identify
    from decompnet.app.twins import rom_print
    net, pid, fid = sdk_case
    code = bytes.fromhex("40026000")*10
    key = rom_print({"target":code,"relocs":"[]"},"mips",True,hex).key
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm',target=?,relocs='[]',meta=? WHERE id=?",
                   (code,json.dumps({'asm_code':'privileged instructions'}),fid))
        db.execute("UPDATE sdk_signatures SET fingerprint=?",(key,))
        if fork:
            db.execute("UPDATE projects SET config=? WHERE id=?",(json.dumps({'kind':'fork','platform':'n64'}),pid))
    if fork:
        monkeypatch.setattr(net,'symbols',lambda _:pytest.fail('imported naming must use its existing object prints'))
    monkeypatch.setattr(net.twins, 'prints', lambda _: {fid:SimpleNamespace(key=key,size=40,asm='privileged instructions')} if fork else {})
    monkeypatch.setattr(net, 'fork_slug', lambda _: 'demo' if fork else None)
    project = net.project_row('demo')
    assert identify(net,project,{}) == {}
    assert identify(net,project,{},include_asm=True)[fid]['names'] == ['sdkHelper']
    calls = []
    def rename(agent,slug,old,new,message):
        calls.append((old,new))
        with net.store.tx() as db:
            db.execute('UPDATE functions SET name=? WHERE id=?',(new,fid))
        return '✅ Renamed'
    monkeypatch.setattr(net, 'rename_symbol', rename)
    monkeypatch.setattr(net, 'rename_symbols', lambda agent,slug,pairs,message: rename(agent,slug,*pairs[0],message))
    assert name_functions(net,'demo') == 0
    row = net.store.one('SELECT *FROM functions WHERE id=?',fid)
    assert row['status'] == 'asm'
    assert json.loads(row['meta'])['asm_code'] == 'privileged instructions'
    assert json.loads(row['meta'])['sdk_display']['name'] == 'sdkHelper'
    assert not json.loads(row['meta']).get('naming')
    assert calls == []
    assert row['name'] == 'func_80001000'
    if not fork:
        assert not net.twins.prints(project)
    # Named metadata and the optional naming cache never make it a C candidate.
    assert identify(net,net.project_row('demo'),{}) == {}


def test_duplicate_rom_assembly_fingerprint_is_not_named(sdk_case, monkeypatch):
    from decompnet.app.twins import rom_print
    net,pid,fid = sdk_case
    code = bytes.fromhex('40026000')*10
    key = rom_print({'target':code,'relocs':'[]'},'mips',True,hex).key
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm',target=?,relocs='[]' WHERE id=?",(code,fid))
        db.execute("INSERT INTO functions(project_id,name,size,status,target,relocs)VALUES(?, ?,40,'asm',?,'[]')",
                   (pid,'func_80002000',code))
        db.execute('UPDATE sdk_signatures SET fingerprint=?',(key,))
    monkeypatch.setattr(net.twins,'prints',lambda _: {})
    monkeypatch.setattr(net,'rename_symbols',lambda *args:pytest.fail('duplicate identity must not rename'))
    assert name_functions(net,'demo') == 0


def test_imported_builtin_name_remains_conservative(sdk_case,monkeypatch):
    net,pid,fid=sdk_case
    monkeypatch.setattr(net,'fork_slug',lambda _: 'demo')
    with net.store.tx() as db:db.execute('UPDATE sdk_signatures SET name=?',('memcpy',))
    monkeypatch.setattr(net,'rename_symbols',lambda *args:pytest.fail('unsupported builtin adapter'))
    monkeypatch.setattr(net,'rename_symbol',lambda *args:pytest.fail('unsupported builtin adapter'))
    assert name_functions(net,'demo')==0


def test_rom_builtin_names_use_guarded_rename_instead_of_blanket_skip(sdk_case,monkeypatch):
    net,pid,fid=sdk_case
    with net.store.tx() as db:db.execute('UPDATE sdk_signatures SET name=?',('memcpy',))
    calls=[]
    def reject(agent,slug,pairs,message):
        calls.extend(pairs)
        return '❌ original byte checks rejected this rename'
    monkeypatch.setattr(net,'rename_symbols',reject)
    assert name_functions(net,'demo')==0
    assert calls==[('func_80001000','memcpy')]
    assert net._function('func_80001000','demo')


def _mips(*words):
    import struct
    return b"".join(struct.pack(">I", w) for w in words)


def test_address_pairs_the_split_left_unrecorded_still_fingerprint_like_the_recorded_copy():
    """The same libultra routine as a game's boot copy, in a segment it loads at run time, came without its `%hi/%lo`
    relocations: it fingerprinted differently, was never named, and the host ran the game's copy (a ROM-interpreted
    osCreateThread dragged in the raw dispatcher). `alt_key` masks the pairs the code itself shows, so the table's
    fingerprint still finds it; the primary key stays what it was."""
    from decompnet.app.twins import rom_print, unrecorded_pairs

    # lui a0 / addiu a0 ; lui t0 / jal ; lw t0 in the jal's delay slot ; jr ra
    recorded_copy = _mips(0x3C048007, 0x24847FB0, 0x3C088001, 0x0C000100, 0x8D080020, 0x03E00008, 0)
    loaded_copy = _mips(0x3C04800B, 0x24841430, 0x3C088001, 0x0C000100, 0x8D080020, 0x03E00008, 0)
    layout = [[0, 5, 0x80077FB0], [4, 6, 0x80077FB0], [8, 5, 0x80010020], [12, 4, 0x80000400], [16, 6, 0x80010020]]
    ours = rom_print({"target": recorded_copy, "relocs": json.dumps(layout)}, "mips", True, hex)
    theirs = rom_print({"target": loaded_copy, "relocs": json.dumps([[12, 4, 0x80000400]])}, "mips", True, hex)
    assert theirs.key != ours.key  # the old behaviour: two keys for one routine
    assert theirs.alt_key == ours.key and ours.alt_key == ""
    assert unrecorded_pairs(loaded_copy, {12}, True) == [(0, 5), (4, 6), (8, 5), (16, 6)]


def test_constants_and_non_ram_pairs_are_not_taken_for_addresses():
    from decompnet.app.twins import unrecorded_pairs

    # lui t0, 0x8000 / ori: a constant; lui a0, 0x0100 / addiu: below RAM; a register rewritten before its use
    code = _mips(0x3C088000, 0x35080001, 0x3C040100, 0x24840800, 0x3C058001, 0x00A02821, 0x24A50010, 0x03E00008, 0)
    assert unrecorded_pairs(code, set(), True) == []


def test_naming_waits_out_another_tasks_build_of_the_fingerprints(sdk_case, monkeypatch):
    # An error report: the startup task failed on ReadPending.
    from decompnet import read_cache
    net, _, fid = sdk_case
    monkeypatch.setattr(read_cache, 'PATIENT_PAUSE', 0)
    renamed, asked, prints = [], [], net.twins.prints

    def busy_once(proj):
        asked.append(1)
        if len(asked) == 1:
            raise read_cache.ReadPending('Synthetic metadata is in flight')
        return prints(proj)
    monkeypatch.setattr(net.twins, 'prints', busy_once)
    monkeypatch.setattr(net, 'rename_symbols', lambda agent, slug, pairs, message: renamed.extend(pairs) or '✅ Renamed')
    assert name_functions(net, 'demo') == 1 and len(asked) > 1
    assert [tuple(pair) for pair in renamed] == [('func_80001000', 'sdkHelper')]
