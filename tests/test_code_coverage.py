"""Coverage checks need only original bytes, mappings and function extents, never source."""
import json
import struct

import pytest

from decompnet.app import code_audit_reviews, code_coverage
from decompnet.app.engine import RomNetwork
from decompnet.arch import mips
from decompnet.arch.mips_gaps import audit


def words(*values):return struct.pack('>'+str(len(values))+'I',*values)


@pytest.mark.parametrize('platform', ['n64','psx','ps2','psp'])
def test_truncated_calls_delay_slots_and_conditional_fallthrough(platform):
    from decompnet.consoles import get
    c=get(platform)
    for data in [words(0x27bdffe8), words(0x0c000400,0), words(0x03e00008), words(0x10800002,0)]:
        if not c.big_endian:data=b''.join(data[i:i+4][::-1] for i in range(0,len(data),4))
        assert c.boundary_reason(data)
    for data in [words(0x03e00008,0),words(0x1000ffff,0),words(0x08000400,0),words(0x0c000400,0,0x03e00008,0)]:
        if not c.big_endian:data=b''.join(data[i:i+4][::-1] for i in range(0,len(data),4))
        assert c.boundary_reason(data) is None


def test_reachable_early_return_does_not_hide_another_fallthrough_path():
    assert mips.boundary_reason(words(0x10800003,0,0x03e00008,0,0x27bdffe8))
    assert mips.boundary_reason(words(0x03e00008,0,0x27bdffe8)) is None  # unreachable bytes


def fixture(tmp_path):
    net=RomNetwork(tmp_path/'coverage.db',tmp_path)
    cfg={'kind':'rom','platform':'n64','rom':{},'segments':[]}
    with net.store.tx() as db:
        pid=db.execute("INSERT INTO projects(slug,name,arch,big_endian,root,config) VALUES('game','game','mips',1,?,?)",(str(tmp_path),json.dumps(cfg))).lastrowid
        # Empty metadata is the important legacy case: it cannot rely on a prior warning.
        db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,status) VALUES(?,'cut',?,4096,4,1,?,'asm')",(pid,0x80001000,words(0x27bdffe8)))
    return net,net.project_row('game')


def test_legacy_assembly_is_visible_as_incomplete_without_mutating_status_or_claims(tmp_path):
    net,proj=fixture(tmp_path);before=dict(net.store.one('SELECT * FROM functions'))
    result=code_coverage.snapshot(net,proj)
    assert result['incomplete_assembly']==1 and result['incomplete_entries'][0]['analysis_state']=='boundary_review'
    assert result['queue_empty'] and result['completion_audit_required']
    assert result['raw_bytes'] is None and result['audit_state']=='required'
    assert not result['whole_game_complete']
    assert dict(net.store.one('SELECT * FROM functions'))==before


def test_dismissed_candidates_do_not_clear_incomplete_targets_and_confirmed_code_is_unresolved(tmp_path):
    net,proj=fixture(tmp_path)
    report={'candidates':[dict(rom_offset=4100,vram=0x80001004,gap_start=4100,gap_end=4200,extent_bytes=12)],'gap_bytes':100,'interior_bytes':20}
    saved=code_audit_reviews.record(net,proj['id'],report,bytes(4200));rid=saved['candidates'][0]['review_id']
    code_audit_reviews.review(net,'game',rid,'confirmed_code','Original calls reach this code.')
    result=code_coverage.snapshot(net,proj)
    assert result['unresolved_candidates']==1 and result['audit_state']=='needs_review'
    code_audit_reviews.review(net,'game',rid,'dismissed','Reviewed as data.')
    result=code_coverage.snapshot(net,proj)
    assert result['unresolved_candidates']==0 and result['audit_state']=='needs_review'
    assert (result['raw_bytes'],result['interior_bytes'])==(100,20)
    # Even an acknowledged, empty audit is not whole-game source completion.
    with net.store.tx() as db:db.execute('UPDATE functions SET target=?',(words(0x03e00008,0),))
    assert not code_coverage.snapshot(net,proj)['whole_game_complete']


def test_changed_layout_requires_completion_audit_again_and_limits_remain_visible(tmp_path):
    net,proj=fixture(tmp_path)
    code_audit_reviews.record(net,proj['id'],{'candidates':[],'hint_scan_limit':True},bytes(4200))
    assert code_coverage.snapshot(net,proj)['search_limited']
    with net.store.tx() as db:db.execute('UPDATE functions SET size=8')
    current=code_coverage.snapshot(net,proj)
    assert current['audit_stale'] and current['completion_audit_required']


def test_source_free_fallthrough_seeds_raw_continuation_not_an_automatic_target():
    image=bytearray(0x1040);image[0x1000:0x1004]=words(0x27bdffe8)
    image[0x1004:0x1010]=words(0,0x03e00008,0x27bd0018)
    functions=[dict(name='cut',rom=0x1000,vram=0x80001000,size=4)]
    result=audit(bytes(image),[dict(rom_start=0x1000,rom_end=0x1004,vram=0x80001000)],functions)
    row=next(r for r in result['candidates'] if r.get('incomplete_function')=='cut')
    assert row['rom_offset']==0x1004 and row['incoming'][0]['kind']=='fallthrough'
    assert row['review_only'] and result['boundary_candidates'][0]['function']=='cut'
    assert functions[0]['size']==4


def test_inside_segment_fallthrough_and_hardware_assembly_are_distinguished():
    image=bytearray(0x1040);image[0x1000:0x1010]=words(0x27bdffe8,0,0x03e00008,0x27bd0018)
    segments=[dict(rom_start=0x1000,rom_end=0x1040,vram=0x80001000)]
    fs=[dict(name='cut',rom=0x1000,vram=0x80001000,size=4)]
    result=audit(bytes(image),segments,fs)
    assert result['interior_bytes']==60
    assert result['candidates'][0]['region']=='unowned segment interior'
    fs[0]['handwritten']=True
    assert not audit(bytes(image),segments,fs)['boundary_candidates']


def test_coverage_gui_escapes_evidence_runs_cpu_once_and_exposes_retry():
    import shutil
    import subprocess
    from pathlib import Path
    node=shutil.which('node')
    if node is None:pytest.skip('needs node')
    subprocess.run([node,str(Path(__file__).with_name('gui_code_coverage.js'))],check=True,capture_output=True,text=True,timeout=60)


def test_coverage_polling_reuses_decoded_boundaries_and_invalidates_target_edits(tmp_path, monkeypatch):
    net, proj = fixture(tmp_path)
    calls = []
    original = code_coverage._boundaries
    def checked(*args):
        calls.append(True)
        return original(*args)
    monkeypatch.setattr(code_coverage, '_boundaries', checked)
    assert code_coverage.snapshot(net, proj)['incomplete_entries']
    assert code_coverage.snapshot(net, proj)['incomplete_entries']
    assert len(calls) == 1
    with net.store.tx() as db:
        db.execute('UPDATE functions SET target=?', (words(0x03e00008, 0),))
    assert not code_coverage.snapshot(net, proj)['incomplete_entries']
    assert len(calls) == 2


def test_coverage_review_and_results_belong_to_collapsible_project_settings():
    from pathlib import Path
    html = (Path(__file__).parents[1] / 'src/decompnet/app/static/index.html').read_text()
    settings = html.index('data-pane="settings"')
    coverage = html.index('id="codeCoveragePanel"')
    results = html.index('id="codeAuditResult"')
    assert settings < coverage < results
    assert html.index('data-pane="matching"') < html.index('id="sourcePrepPanel"') < settings
    assert '<details class="panel settings-disclosure" id="codeCoveragePanel"' in html
    assert '<details id="coverageAuditTechnical"' in html


def test_boundary_transport_pages_complete_bytes_and_preserves_findings(tmp_path,monkeypatch):
    from decompnet.app.boundary_repairs import reason
    from decompnet.network import IN_BUILD
    net,proj=fixture(tmp_path)
    targets=[None,b'',bytes(4),words(0x27bdffe8),words(0x03e00008,0),words(0x0c000400,0),
             words(0x03e00008,0)+bytes(range(256))*32,b'\x00\xff\x80']
    with net.store.tx() as db:
        for i in range(300):
            db.execute('INSERT INTO functions(project_id,name,vram,size,target,status,meta) VALUES(?,?,?,?,?,?,?)',
                       (proj['id'],f'名字\0{i}',2**60+i,4,targets[i%len(targets)],'open',
                        json.dumps({'boundary_tail_review':'retained review','boundary_override':bool(i%2)})))
        db.execute("INSERT INTO functions(project_id,name,size,target,status,meta) VALUES(1,'gone',4,?,'open',?)",(words(0x27bdffe8),json.dumps({'gone':True})))
        db.execute("INSERT INTO functions(project_id,name,size,target,status) VALUES(1,'exact',4,?,'matched')",(words(0x27bdffe8),))
        db.execute("INSERT INTO projects(id,slug,name,arch,root,config) VALUES(2,'other','Other','mips','.','{}')")
        db.execute("INSERT INTO functions(project_id,name,size,target,status) VALUES(2,'other_cut',4,?,'open')",(words(0x27bdffe8),))
    original=net.project_store(proj['id']).all
    rows=original(f"SELECT name,vram,size,target,status,meta FROM functions WHERE project_id=? AND {IN_BUILD} AND status!='matched'",proj['id'])
    console=net.console(proj);expected=[]
    for row in rows:
        if warning:=reason(console,row):
            expected.append({'function':row['name'],'vram':row['vram'],'size':row['size'],'stored_status':row['status'],
                             'analysis_state':'boundary_review','reason':warning,'override':bool(json.loads(row['meta'] or '{}').get('boundary_override'))})
    reads=[]
    def counted(sql,*args):
        result=original(sql,*args)
        if 'FROM candidates GROUP BY' in sql:reads.append(len(result))
        return result
    monkeypatch.setattr(net.project_store(proj['id']),'all',counted)
    # Observe exact complete bytes delivered to the real boundary reviewer.
    seen=[]
    def checked(c,row):
        seen.append(row['target'])
        return reason(c,row)
    monkeypatch.setattr('decompnet.app.boundary_repairs.reason',checked)
    assert code_coverage._boundaries(net,proj)==expected
    assert seen==[row['target'] for row in rows]
    assert reads==[3]  # 301 complete records, bounded to 128 per native row.
    with pytest.raises(ValueError):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET target=? WHERE name='cut'",(words(0x03e00008,0),))
            assert not any(r['function']=='cut' for r in code_coverage.boundaries(net,proj))
            raise ValueError('rollback')
    assert any(r['function']=='cut' for r in code_coverage.boundaries(net,proj))


def test_a_claims_recheck_under_the_writer_reuses_the_committed_blocked_set(tmp_path, monkeypatch):
    """Network.claim_row rechecks the blocked set inside its write transaction: rebuilding it there scanned every open
    function's bytes while every other writer of the game waited. A same-version entry answers; the transaction's own
    write makes it build again, and what it builds from uncommitted rows is never kept for anyone else."""
    from decompnet.app import boundary_repairs
    from tests.test_claims import _game
    net, pid = _game(tmp_path, [('first', 8, 'open'), ('second', 8, 'open')])
    proj = net._project('game')
    store = net.project_store(pid)
    scans = []
    real = boundary_repairs.reason
    monkeypatch.setattr(boundary_repairs, 'reason', lambda console, row: scans.append(row['name']) or real(console, row))
    committed = boundary_repairs.blocked(net, proj)
    assert len(scans) == 2
    with store.tx():
        assert boundary_repairs.blocked(net, proj) == committed and len(scans) == 2
    with store.tx() as db:
        db.execute("UPDATE functions SET target=? WHERE project_id=? AND name='first'", (bytes(4), pid))
        inside = boundary_repairs.blocked(net, proj)
        assert len(scans) == 4 and inside != committed  # (a single nop is held for boundary review)
        db.execute("UPDATE functions SET target=NULL WHERE project_id=? AND name='first'", (pid,))
    # The rows went back, but their revision moved: a reader outside builds once more, from committed rows.
    assert boundary_repairs.blocked(net, proj) == committed and len(scans) == 6
