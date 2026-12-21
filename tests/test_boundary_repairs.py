"""Boundary decisions preserve original evidence, history and existing matches."""
import json
import struct
import time

import pytest

from decompnet.app import boundary_repairs as repair
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError


def raw(*words):return struct.pack('>'+str(len(words))+'I',*words)


@pytest.fixture
def game(tmp_path,monkeypatch):
    net=RomNetwork(tmp_path/'db',tmp_path)
    image=raw(0x03e00008,0x27bd0018,0x03e00008,0,0x03e00008,0,0,0)
    (tmp_path/'rom.z64').write_bytes(image)
    cfg={'kind':'rom','platform':'n64','big_endian':True,'gp':0,'rom':{'file':'rom.z64'},
         'compiler':{'toolchain':'gcc-2.7.2-kmc','flags':['-O2']},
         'segments':[{'name':'code','rom_start':0,'rom_end':len(image),'vram':0x80001000}]}
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,root,arch,big_endian,config) VALUES(1,'game','Game',?,'mips',1,?)",(str(tmp_path),json.dumps(cfg)))
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at) VALUES(1,1,'',0)")
        for name,offset,size,status in [('head',0,4,'open'),('tail',4,4,'open'),('intact',8,8,'matched'),('normal',16,8,'open'),('padding',24,4,'open')]:
            db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status,best_source,best_score,matched_source) VALUES(1,?,?,?,?,?,?, '[]','','code',?,'saved C',100,?)",
                       (name,0x80001000+offset,offset,size,size//4,image[offset:offset+size],status,'matched C' if status=='matched' else None))
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,?,?,?,'func')",(name,0x80001000+offset,size))
    checked=[]
    monkeypatch.setattr(net,'regression_test',lambda *args,**kwargs:checked.append(True) or [])
    return net,checked


def decide(net,name,action,**kwargs):
    plan=repair.preview(net,'game',name,action,kwargs.get('end'))
    return repair.apply(net,'game',name,action,plan['revision'],plan['image'],kwargs.get('end'),note='Reviewed original flow')


def test_audit_quarantines_fragments_but_not_valid_small_functions(game):
    net,_=game
    findings=repair.audit(net,'game')['findings']
    assert {r['function'] for r in findings}=={'head','tail','padding'}
    blocked=repair.blocked(net,net.project_row('game'))
    assert net._function('head','game')['id'] in blocked
    assert net._function('normal','game')['id'] not in blocked
    agent,_=net.local_agent('worker')
    assert net.claim_row(agent,'game')['name']=='normal'
    why,todo=net.selection_wait_reason('game',agent)
    assert 'waiting for boundary review' in why and 'Review & repair boundaries' in todo
    with pytest.raises(NetworkError,match='review'):
        other,_=net.local_agent('other')
        net.claim_row(other,'game','head')


def test_delay_slot_preview_apply_and_undo_preserve_child_history(game):
    net,checked=game
    head=dict(net._function('head','game'));tail=dict(net._function('tail','game'))
    with net.store.tx() as db:
        db.execute('INSERT INTO attempts(function_id,score,compiled,source,created_at) VALUES(?,100,1,?,?)',(tail['id'],'old tail C',time.time()))
        db.execute('INSERT INTO notes(function_id,text,created_at) VALUES(?,?,?)',(tail['id'],'original note',time.time()))
    plan=repair.preview(net,'game','head','delay_slot')
    assert plan['new_size']==8 and {r['name'] for r in plan['affected']}=={'head','tail'}
    result=decide(net,'head','delay_slot')
    new=net._function('head','game')
    assert new['target']==head['target']+tail['target'] and new['best_score'] is None
    assert new['best_source']=='saved C' and net._function('tail','game')['gone_mark'] is not None
    assert net.store.one('SELECT function_id FROM attempts')['function_id']==tail['id']
    assert net.store.one('SELECT text FROM notes')['text']=='original note'
    assert net._function('intact','game')['status']=='matched' and checked
    repair.undo(net,'game',result['key'])
    assert dict(net._function('head','game'))==head
    assert dict(net._function('tail','game'))==tail


def test_decisions_keep_the_split_data_references(game):
    """A decision rebuilt the extent from raw words, which carry only jumps: the split's `%hi`/`%lo` data references
    were lost, so the judge could not place a candidate's own literals and charged every named address."""
    net,_=game
    tail=net._function('tail','game')
    with net.store.tx() as db:db.execute('UPDATE functions SET relocs=? WHERE id=?',(json.dumps([[0,5,0x80008260]]),tail['id']))
    result=decide(net,'head','delay_slot')
    assert [4,5,0x80008260] in json.loads(net._function('head','game')['relocs'])
    repair.undo(net,'game',result['key'])
    assert json.loads(net._function('head','game')['relocs'])==[]


def test_restore_gives_back_references_older_decisions_dropped_and_undo_still_works(game,monkeypatch):
    net,_=game
    tail=net._function('tail','game')
    with net.store.tx() as db:db.execute('UPDATE functions SET relocs=? WHERE id=?',(json.dumps([[0,5,0x80008260]]),tail['id']))
    with monkeypatch.context() as m:
        m.setattr(repair,'_ANNOTATION',{})
        m.setattr(repair,'_carried',lambda found,vram,code,relocs:relocs)  # as decisions were saved before
        result=decide(net,'head','delay_slot')
    assert not any(r[1]==5 for r in json.loads(net._function('head','game')['relocs']))
    assert repair.restore_relocs(net,net.project_row('game'))==1
    assert [4,5,0x80008260] in json.loads(net._function('head','game')['relocs'])
    assert repair.restore_relocs(net,net.project_row('game'))==0  # idempotent
    repair.undo(net,'game',result['key'])
    assert net._function('head','game')['size']==4


def test_rebuilt_lines_carry_the_split_annotations(tmp_path,monkeypatch):
    """The stored assembly says `%hi`/`%lo` again, so the float-literal families (which read `lwc1 %lo(S)($at)`) fire."""
    net,_=layout(tmp_path,monkeypatch,[('head',[0x3C018001],'open'),('tail',[0xC4348274,0x03E00008,0],'open')])
    with net.store.tx() as db:
        db.execute("UPDATE functions SET relocs=? WHERE name='head'",(json.dumps([[0,5,0x80008274]]),))
        db.execute("UPDATE functions SET relocs=? WHERE name='tail'",(json.dumps([[0,6,0x80008274]]),))
    with monkeypatch.context() as m:
        m.setattr(repair,'_ANNOTATION',{})
        m.setattr(repair,'_carried',lambda found,vram,code,relocs:relocs)  # a decision saved before the fix
        m.setattr(repair,'joined_pairs',lambda proj,raw,vram,found:found)
        result=decide(net,'tail','join_previous')
    head=net._function('head','game')
    assert '%hi' not in head['asm'] and not [r for r in json.loads(head['relocs']) if r[1]!=4]
    assert repair.restore_relocs(net,net.project_row('game'))==1
    head=net._function('head','game')
    assert '%hi(D_80008274)' in head['asm'] and '%lo(D_80008274)($at)' in head['asm']
    assert [0,5,0x80008274] in json.loads(head['relocs']) and [4,6,0x80008274] in json.loads(head['relocs'])
    assert repair.restore_relocs(net,net.project_row('game'))==0
    repair.undo(net,'game',result['key'])
    assert net._function('head','game')['size']==4


def test_join_pairs_the_hi_lo_the_pieces_never_recorded(tmp_path,monkeypatch):
    """A function cut with its `lui` in one piece and the `lw` in the next (or recovered from a slot the split never
    symbolised): neither piece has the pair, and the joined target must, or a correct C can't score 0."""
    net,_=layout(tmp_path,monkeypatch,[('head',[0x27BDFFE8,0x3C028011],'open'),
                                       ('tail',[0x8C427824,0x3C048012,0x2484FD88,0x03E00008,0x27BD0018],'open')])
    decide(net,'tail','join_previous')
    head=net._function('head','game')
    relocs=json.loads(head['relocs'])
    assert [4,5,0x80117824] in relocs and [8,6,0x80117824] in relocs
    assert [12,5,0x8011FD88] in relocs and [16,6,0x8011FD88] in relocs
    assert '%hi(' in head['asm'] and '%lo(' in head['asm']


def test_join_preserves_ids_and_undo(game):
    net,_=game
    result=decide(net,'tail','join_previous')
    assert net._function('head','game')['size']==8
    assert net._function('tail','game')['gone_mark'] is not None
    repair.undo(net,'game',result['key'])
    assert net._function('tail','game')['gone_mark'] is None


def test_padding_classification_is_not_a_match_and_undo_restores_queue(game):
    net,_=game
    result=decide(net,'padding','padding')
    fn=net._function('padding','game')
    assert fn['gone_mark'] is not None and fn['status']=='open'
    from decompnet.app.code_coverage import snapshot
    assert snapshot(net,net.project_row('game'))['classified_noncode']['n']==1
    repair.undo(net,'game',result['key'])
    assert net._function('padding','game')['gone_mark'] is None


def test_keep_is_an_explicit_reversible_override(game):
    net,_=game
    result=decide(net,'head','keep')
    assert net._function('head','game')['id'] not in repair.blocked(net,net.project_row('game'))
    repair.undo(net,'game',result['key'])
    assert net._function('head','game')['id'] in repair.blocked(net,net.project_row('game'))


def test_stale_preview_claims_and_match_regression_reject_without_changes(game,monkeypatch):
    net,_=game
    plan=repair.preview(net,'game','head','delay_slot')
    before=net._function('head','game')['target']
    with net.store.tx() as db:db.execute("UPDATE functions SET status='asm' WHERE name='head'")
    with pytest.raises(NetworkError,match='changed'):
        repair.apply(net,'game','head','delay_slot',plan['revision'],plan['image'],note='evidence')
    assert net._function('head','game')['target']==before
    monkeypatch.setattr(net,'regression_test',lambda *args,**kwargs:[('intact','failed')])
    with pytest.raises(NetworkError,match='reverified'):decide(net,'head','delay_slot')
    assert not repair.audit(net,'game')['history']


def test_reject_matched_overlap_and_mapping_ambiguity(game):
    net,_=game
    with pytest.raises(NetworkError,match='matched'):repair.preview(net,'game','head','adjust',0x80001010)
    cfg=net.cfg(net.project_row('game'));cfg=json.loads(json.dumps(cfg));cfg['segments'].append(cfg['segments'][0])
    with net.store.tx() as db:db.execute('UPDATE projects SET config=?',(json.dumps(cfg),))
    with pytest.raises(NetworkError,match='unambiguous'):repair.preview(net,'game','head','delay_slot')


def test_undo_rejects_new_attempts(game):
    net,_=game
    result=decide(net,'head','delay_slot')
    with net.store.tx() as db:db.execute('INSERT INTO attempts(function_id,score,compiled,created_at) VALUES(?,90,1,?)',(net._function('head','game')['id'],time.time()))
    with pytest.raises(NetworkError,match='New attempts'):repair.undo(net,'game',result['key'])


def test_custom_end_retains_tail_and_undo_refuses_new_work(game):
    net,_=game
    result=decide(net,'normal','adjust',end=0x80001014)
    tail=net.store.one("SELECT * FROM functions WHERE name='boundary_tail_80001014'")
    assert tail and tail['target']==bytes(4) and tail['gone_mark'] is None
    assert tail['id'] in repair.blocked(net,net.project_row('game'))
    repair.undo(net,'game',result['key'])
    assert net._function('normal','game')['size']==8
    assert net.store.one('SELECT gone_mark FROM functions WHERE id=?',tail['id'])['gone_mark'] is not None


def test_foreign_project_undo_and_active_claim_are_rejected(game):
    net,_=game
    with pytest.raises(NetworkError,match='this project'):repair.undo(net,'game','boundary-repair:999:other')
    worker,_=net.local_agent('active')
    fn=net._function('tail','game')
    with net.store.tx() as db:db.execute('INSERT INTO claims VALUES(?,?,?,?)',(fn['id'],worker.id,time.time(),time.time()+3600))
    with pytest.raises(NetworkError,match='claims'):repair.preview(net,'game','head','delay_slot')


def test_undo_refuses_header_changes_and_apply_refuses_image_changes(game):
    net,_=game
    plan=repair.preview(net,'game','head','delay_slot')
    image=net._rom(net.project_row('game'))[0]
    path=__import__('pathlib').Path(net.project_row('game')['root'])/'rom.z64'
    path.write_bytes(image[:-4]+b'1234')
    with pytest.raises(NetworkError,match='changed'):
        repair.apply(net,'game','head','delay_slot',plan['revision'],plan['image'],note='evidence')
    path.write_bytes(image)
    result=decide(net,'head','delay_slot')
    with net.store.tx() as db:db.execute("UPDATE context_versions SET header='changed'")
    with pytest.raises(NetworkError,match='headers changed'):repair.undo(net,'game',result['key'])


@pytest.mark.parametrize('platform',['n64','psx','ps2','psp'])
def test_boundary_checks_use_console_byte_order_and_keep_valid_tiny_functions(platform):
    from decompnet.consoles import get
    console=get(platform)
    def bytes_for(*words):return struct.pack(('>' if console.big_endian else '<')+str(len(words))+'I',*words)
    assert repair.reason(console,{'status':'open','target':bytes_for(0x03e00008),'meta':'{}'})
    assert repair.reason(console,{'status':'open','target':bytes_for(0x03e00008,0),'meta':'{}'}) is None
    assert repair.reason(console,{'status':'open','target':bytes(4),'meta':'{}'})


def test_reviewed_classification_does_not_delete_history_and_archives_cannot_be_claimed(game):
    net,_=game
    result=decide(net,'padding','data')
    assert net._function('padding','game')['gone_mark'] is not None
    agent,_=net.local_agent('worker')
    with pytest.raises(NetworkError,match='archived'):
        net.claim_row(agent,'game','padding')
    repair.undo(net,'game',result['key'])
    assert net._function('padding','game')['target']==bytes(4)


def test_shared_room_repairs_are_blocked_and_newer_metadata_prevents_undo(game):
    net,_=game
    net.rooms['game']=object()
    with pytest.raises(NetworkError,match='room'):decide(net,'head','delay_slot')
    net.rooms.clear()
    result=decide(net,'head','delay_slot')
    with net.store.tx() as db:db.execute("UPDATE functions SET meta=json_set(meta,'$.newer_decision',1) WHERE name='head'")
    with pytest.raises(NetworkError,match='newer work'):repair.undo(net,'game',result['key'])


@pytest.mark.parametrize('platform',['n64','psx','ps2','psp'])
def test_delay_slot_repair_uses_each_console_target_adapter(game,platform):
    from pathlib import Path

    from decompnet.consoles import get
    net,_=game;console=get(platform);proj=net.project_row('game');cfg=json.loads(proj['config'])
    cfg['platform']=platform;cfg['big_endian']=console.big_endian
    path=Path(proj['root'])/'rom.z64';image=path.read_bytes()
    if not console.big_endian:image=b''.join(image[i:i+4][::-1] for i in range(0,len(image),4))
    path.write_bytes(image)
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?,big_endian=?',(json.dumps(cfg),int(console.big_endian)))
        for fn in net.store.all('SELECT * FROM functions'):
            db.execute('UPDATE functions SET target=? WHERE id=?',(image[fn['rom_offset']:fn['rom_offset']+fn['size']],fn['id']))
    result=decide(net,'head','delay_slot')
    assert net._function('head','game')['target']==image[:8]
    repair.undo(net,'game',result['key'])
    assert net._function('head','game')['target']==image[:4]


def test_unrelated_worker_can_improve_during_match_verification(game,monkeypatch):
    net,_=game
    def verify(*args,**kwargs):
        with net.store.tx() as db:db.execute("UPDATE functions SET best_score=95 WHERE name='normal'")
        return []
    monkeypatch.setattr(net,'regression_test',verify)
    decide(net,'head','delay_slot')
    assert net._function('head','game')['size']==8
    assert net._function('normal','game')['best_score']==95


JR_RA,NOP,STEP,FRAME,UNFRAME=0x03e00008,0,0x25080001,0x27bdffe8,0x27bd0018
BASE=0x80001000


def jal(address):return 0x0c000000|((address&0x0fffffff)>>2)


def layout(tmp_path,monkeypatch,pieces):
    """A tiny mapped MIPS game of (name, words, status) pieces laid end to end."""
    net=RomNetwork(tmp_path/'db',tmp_path);image=b''.join(raw(*words) for _,words,_ in pieces)
    (tmp_path/'rom.z64').write_bytes(image)
    cfg={'kind':'rom','platform':'n64','big_endian':True,'gp':0,'rom':{'file':'rom.z64'},
         'compiler':{'toolchain':'gcc-2.7.2-kmc','flags':['-O2']},'segments':[{'name':'code','rom_start':0,'rom_end':len(image),'vram':BASE}]}
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,root,arch,big_endian,config) VALUES(1,'game','Game',?,'mips',1,?)",(str(tmp_path),json.dumps(cfg)))
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at) VALUES(1,1,'',0)")
        offset=0
        for name,words,status in pieces:
            size=4*len(words)
            db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status,matched_source) VALUES(1,?,?,?,?,?,?,'[]','','code',?,?)",
                       (name,BASE+offset,offset,size,len(words),image[offset:offset+size],status,'matched C' if status=='matched' else None))
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,?,?,?,'func')",(name,BASE+offset,size))
            offset+=size
    checked=[]
    monkeypatch.setattr(net,'regression_test',lambda *args,**kwargs:checked.append(True) or [])
    return net,checked


def test_safe_fixes_apply_settled_repairs_once_and_leave_the_rest(game):
    net,checked=game
    result=repair.apply_safe(net,'game')
    assert [f['action'] for f in result['fixed']]==['delay_slot'] and result['remaining']==1
    assert net._function('head','game')['size']==8 and net._function('tail','game')['gone_mark'] is not None
    assert {f['function'] for f in repair.audit(net,'game')['findings']}=={'padding'}  # a lone nop needs a person
    assert len(checked)==1  # matches are reverified once per run, not once per fix
    history=repair.audit(net,'game')['history']
    assert len(history)==1 and history[0]['evidence'].startswith('Automatic safe fix')
    repair.undo(net,'game',history[0]['key'])
    assert net._function('head','game')['size']==4 and net._function('tail','game')['gone_mark'] is None
    assert repair.apply_safe(net,'game')['fixed']  # undone fixes are offered again


def test_safe_fixes_join_code_that_runs_on_into_the_next_piece(tmp_path,monkeypatch):
    net,_=layout(tmp_path,monkeypatch,[('start',[STEP,STEP],'open'),('rest',[JR_RA,NOP],'open'),('after',[JR_RA,NOP],'open')])
    result=repair.apply_safe(net,'game')
    assert [(f['flagged'],f['action'],f['function']) for f in result['fixed']]==[('start','join_previous','start')]
    assert net._function('start','game')['size']==16 and net._function('rest','game')['gone_mark'] is not None
    assert net._function('after','game')['gone_mark'] is None and result['remaining']==0


@pytest.mark.parametrize('branches_to_tail', [False, True])
def test_safe_join_after_return_requires_a_branch_into_the_tail(tmp_path, monkeypatch, branches_to_tail):
    first = 0x10400003 if branches_to_tail else STEP
    net,_ = layout(tmp_path,monkeypatch,[('head',[first,NOP,JR_RA,NOP],'open'),
                                       ('tail',[STEP,JR_RA,NOP],'open')])
    proj = net.project_row('game')
    plan = repair._preview(net,proj,net._function('tail','game'),'join_previous')
    assert bool(repair._safe(net,proj,net.console(proj),plan,set())) == branches_to_tail


def test_safe_fix_does_not_join_data_after_a_closed_return(tmp_path, monkeypatch):
    net,_ = layout(tmp_path,monkeypatch,[('closed',[STEP,JR_RA,NOP],'asm'),
                                       ('data',[0x80146810,0x80400000],'open')])
    assert not repair.apply_safe(net,'game')['fixed']
    assert net._function('closed','game')['size'] == 12
    assert net._function('data','game')['gone_mark'] is None


@pytest.mark.parametrize('case',['call that never returns','own stack frame','called directly','matched','claimed','set aside by you'])
def test_safe_fixes_never_absorb_a_separate_function(tmp_path,monkeypatch,case):
    first=[jal(BASE+0x100),NOP] if case=='call that never returns' else [STEP]
    second=[FRAME,JR_RA,UNFRAME] if case=='own stack frame' else [JR_RA,NOP]
    caller=[jal(BASE+4*len(first)),NOP,JR_RA,NOP] if case=='called directly' else [JR_RA,NOP]
    net,_=layout(tmp_path,monkeypatch,[('first',first,'open'),('second',second,'matched' if case=='matched' else 'open'),('caller',caller,'open')])
    if case=='claimed':
        worker,_=net.local_agent('worker')
        with net.store.tx() as db:db.execute('INSERT INTO claims VALUES(?,?,?,?)',(net._function('second','game')['id'],worker.id,time.time(),time.time()+3600))
    if case=='set aside by you':net.set_aside_by_you('second','game','hand-written')
    result=repair.apply_safe(net,'game')
    assert result['fixed']==[] and result['remaining']==1
    assert net._function('first','game')['size']==4*len(first) and not repair.audit(net,'game')['history']


def test_safe_fixes_respect_rooms_and_reviewed_entries(game):
    net,checked=game
    decide(net,'head','keep')
    assert repair.apply_safe(net,'game')['fixed']==[]  # a kept entry was a person's decision
    net.rooms['game']=object()
    with pytest.raises(NetworkError,match='room'):repair.apply_safe(net,'game')


FILL=0x331f630f  # leftover bytes an assembler wrote as 8-byte alignment (decodes as andi $ra, ...)
LOAD=0x8c820000


@pytest.mark.parametrize('case',['filler','pointed at','8-aligned','no entry after','set aside by you'])
def test_safe_fixes_archive_one_alignment_word_between_a_return_and_the_next_entry(tmp_path,monkeypatch,case):
    before=[LOAD,LOAD,JR_RA,NOP] if case=='8-aligned' else [LOAD,JR_RA,NOP]
    after=[LOAD,JR_RA,NOP] if case=='no entry after' else [FRAME,JR_RA,UNFRAME]
    pieces=[('returns',before,'open'),('filler',[FILL],'open'),('entry',after,'open')]
    if case=='pointed at':pieces.append(('table',[BASE+4*len(before),JR_RA,NOP],'open'))
    net,_=layout(tmp_path,monkeypatch,pieces)
    if case=='set aside by you':net.set_aside_by_you('filler','game','hand-written')
    result=repair.apply_safe(net,'game')
    fixed=[(f['flagged'],f['action']) for f in result['fixed']]
    if case=='filler':
        assert fixed==[('filler','padding')] and result['remaining']==0
        assert net._function('filler','game')['gone_mark'] is not None
        assert [net._function(n,'game')['size'] for n in ('returns','entry')]==[12,12]  # neighbours untouched
    else:
        assert ('filler','padding') not in fixed


@pytest.mark.parametrize('case',['one word','after an archived word','pointed at','unaligned entry'])
def test_safe_fixes_archive_zero_alignment_between_a_return_and_the_next_entry(tmp_path,monkeypatch,case):
    """An N64 game kept 17 lone `nop` entries of 16-byte alignment, some beside a word already archived."""
    zeros=[NOP]
    before=[LOAD,LOAD,JR_RA,NOP] if case=='unaligned entry' else [LOAD,JR_RA,NOP]
    pieces=[('returns',before,'open')]
    if case=='after an archived word':pieces.append(('archived',[NOP],'open'))
    pieces+=[('zeros',zeros,'open'),('entry',[FRAME,JR_RA,UNFRAME],'open')]
    if case=='pointed at':pieces.append(('table',[BASE+4*len(before),JR_RA,NOP],'open'))
    if case=='after an archived word':pieces[0]=('returns',[LOAD,LOAD,JR_RA,NOP],'open')
    net,_=layout(tmp_path,monkeypatch,pieces)
    if case=='after an archived word':
        with net.store.tx() as db:db.execute("UPDATE functions SET gone_mark=1 WHERE name='archived'")
    result=repair.apply_safe(net,'game')
    fixed=[(f['flagged'],f['action']) for f in result['fixed']]
    if case in ('one word','after an archived word'):
        assert ('zeros','padding') in fixed and net._function('zeros','game')['gone_mark'] is not None
        assert net._function('entry','game')['size']==12  # the entry after is untouched
    else:
        assert ('zeros','padding') not in fixed


def test_one_match_that_no_longer_reverifies_does_not_stop_unrelated_safe_fixes(game,monkeypatch):
    """Each fix reverifies the matches that refer into it; a match broken elsewhere (an N64 game's overlay switches)
    used to stop every fix in the project."""
    net,_=game
    monkeypatch.setattr(net,'regression_test',lambda *args,only=None,**kwargs:
                        [('elsewhere','compiles but no longer matches')] if only is None else [])
    result=repair.apply_safe(net,'game')
    assert [f['action'] for f in result['fixed']]==['delay_slot']


def overlap(net,name,extra):
    """Give `name` the next `extra` words of the image too, overlapping the entry after it (as spimdisasm does)."""
    fn=net._function(name,'game');image=(net.project_row('game')['root']+'/rom.z64')
    data=open(image,'rb').read()[fn['rom_offset']:fn['rom_offset']+fn['size']+4*extra]
    with net.store.tx() as db:
        db.execute('UPDATE functions SET size=?,n_insns=?,target=? WHERE id=?',(len(data),len(data)//4,data,fn['id']))


def test_safe_fixes_archive_filler_that_decodes_as_a_jump_with_its_borrowed_delay_slot(tmp_path,monkeypatch):
    net,_=layout(tmp_path,monkeypatch,[('returns',[LOAD,JR_RA,NOP],'open'),('filler',[jal(0x8b53c0fc)],'open'),('entry',[FRAME,JR_RA,UNFRAME],'open')])
    overlap(net,'filler',1)
    result=repair.apply_safe(net,'game')
    assert [(f['flagged'],f['action']) for f in result['fixed']]==[('filler','padding')] and result['remaining']==0
    assert net._function('entry','game')['gone_mark'] is None and net._function('entry','game')['size']==12


@pytest.mark.parametrize('case',['delay slot','own word'])
def test_safe_fixes_never_start_a_function_on_the_delay_slot_of_the_entry_before(tmp_path,monkeypatch,case):
    # The entry before lacks its delay slot and is claimed, so it can't take its slot back now; the lone slot word
    # must not be joined to the function after it instead.
    first=[LOAD,JR_RA] if case=='delay slot' else [LOAD,JR_RA,NOP]
    net,_=layout(tmp_path,monkeypatch,[('first',first,'open'),('slot',[NOP],'open'),('after',[STEP,JR_RA,NOP],'open')])
    worker,_=net.local_agent('worker')
    with net.store.tx() as db:db.execute('INSERT INTO claims VALUES(?,?,?,?)',(net._function('first','game')['id'],worker.id,time.time(),time.time()+3600))
    result=repair.apply_safe(net,'game')
    joined=('slot','join_previous','slot') in [(f['flagged'],f['action'],f['function']) for f in result['fixed']]
    if case=='delay slot':
        assert not joined and net._function('after','game')['gone_mark'] is None
    else:  # a word after a complete function is not borrowed: the guard leaves that join alone
        assert joined


LW_RA=0x8fbf0014


@pytest.mark.parametrize('case',['epilogue','other frame','no saved return address','own frame'])
def test_safe_fixes_join_the_ending_that_pops_this_frame_after_a_call(tmp_path,monkeypatch,case):
    callee=BASE+0x40
    head=[FRAME,0xafbf0014,LOAD,jal(callee),NOP]
    ending={'epilogue':[LOAD,LW_RA,JR_RA,UNFRAME],'other frame':[LOAD,LW_RA,JR_RA,0x27bd0020],
            'no saved return address':[LOAD,LOAD,JR_RA,UNFRAME],'own frame':[FRAME,LW_RA,JR_RA,UNFRAME]}[case]
    words=head+ending
    net,_=layout(tmp_path,monkeypatch,[('head',head,'open'),('ending',ending,'open'),('pad',[0]*(16-len(words)),'open'),('callee',[JR_RA,NOP],'open')])
    result=repair.apply_safe(net,'game')
    fixed=[(f['flagged'],f['action'],f['function']) for f in result['fixed']]
    if case=='epilogue':
        assert fixed==[('head','join_previous','head')] and net._function('head','game')['size']==36
        assert repair.audit(net,'game')['history'][0]['evidence']==repair.SAFE_NOTE['epilogue']
    else:
        assert fixed==[] and net._function('head','game')['size']==20


@pytest.mark.parametrize('case',['duplicate','container flagged','different mapping'])
def test_safe_fixes_archive_an_entry_that_only_repeats_part_of_a_complete_one(tmp_path,monkeypatch,case):
    whole=[FRAME,STEP,JR_RA,UNFRAME] if case!='container flagged' else [FRAME,STEP,STEP,STEP]
    net,_=layout(tmp_path,monkeypatch,[('whole',whole,'open'),('after',[JR_RA,NOP],'matched')])
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status) VALUES(1,'dup',?,0,4,1,?,'[]','','code','asm')",
                   (BASE+(0x100 if case=='different mapping' else 0),raw(FRAME)))
    result=repair.apply_safe(net,'game')
    fixed=[(f['flagged'],f['action']) for f in result['fixed']]
    if case=='duplicate':
        assert fixed==[('dup','padding')] and net._function('dup','game')['gone_mark'] is not None
        assert net._function('whole','game')['size']==16
    else:
        assert ('dup','padding') not in fixed and net._function('dup','game')['gone_mark'] is None


@pytest.mark.parametrize('case',['before the return','on the delay slot','after the return','after a call'])
def test_agents_cannot_split_a_function_where_the_first_part_runs_on_into_the_second(tmp_path,monkeypatch,case):
    getter=[0x3c02800b,0x8c423630,JR_RA,NOP]  # lui; lw; jr $ra; nop
    words=getter+getter if case=='after the return' else [FRAME,jal(BASE+0x40),NOP]+getter if case=='after a call' else getter
    net,_=layout(tmp_path,monkeypatch,[('merged',words,'open')])
    import rabbitizer

    from decompnet.rom.split import AsmLine, RomFunction, function_asm
    lines=[AsmLine(4*i,BASE+4*i,w,rabbitizer.Instruction(w,BASE+4*i).getOpcodeName(),
                   rabbitizer.Instruction(w,BASE+4*i).disassemble().split(None,1)[-1]) for i,w in enumerate(words)]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET asm=? WHERE name='merged'",(function_asm(RomFunction('merged',BASE,0,'code',lines,None)),))
    at={'before the return':8,'on the delay slot':12,'after the return':16,'after a call':12}[case]
    agent,_=net.local_agent('worker')
    if case in ('after the return','after a call'):
        assert net.split_function(agent,'game','merged',f'0x{BASE+at:08X}').startswith('✅')
    else:
        with pytest.raises(NetworkError,match='report_boundary'):net.split_function(agent,'game','merged',f'0x{BASE+at:08X}')
        assert net._function('merged','game')['size']==len(words)*4
        assert net.split_rom_by_you('game','merged',f'0x{BASE+at:08X}').startswith('✅')  # a person decides


def test_safe_fixes_never_join_a_piece_that_holds_another_function(tmp_path,monkeypatch):
    # The piece continues the head's code, returns, then a separate function opens its own frame inside it.
    net,_=layout(tmp_path,monkeypatch,[('head',[FRAME,LOAD],'open'),('piece',[LOAD,JR_RA,UNFRAME,FRAME,LOAD,JR_RA,UNFRAME],'open')])
    result=repair.apply_safe(net,'game')
    assert ('head','join_previous','head') not in [(f['flagged'],f['action'],f['function']) for f in result['fixed']]
    assert net._function('piece','game')['gone_mark'] is None and net._function('head','game')['size']==8


@pytest.mark.parametrize('case',['bare return','called','real code'])
def test_your_join_may_take_back_a_return_matched_as_an_empty_function(tmp_path,monkeypatch,case):
    tail=[JR_RA,NOP] if case!='real code' else [LOAD,JR_RA]
    pieces=[('getter',[0x3c02800b,0x8c423630],'open'),('tail',tail,'matched'),('after',[JR_RA,NOP],'open')]
    if case=='called':pieces.append(('caller',[jal(BASE+8),NOP,JR_RA,NOP],'open'))
    net,_=layout(tmp_path,monkeypatch,pieces)
    if case=='called':
        with net.store.tx() as db:db.execute("UPDATE functions SET relocs=? WHERE name='caller'",(json.dumps([[0,4,BASE+8]]),))
    if case=='bare return':
        assert net.join_rom_functions('game',['getter','tail'],'cut before its return').startswith('Joined')
        assert net._function('getter','game')['size']==16 and repair.audit(net,'game')['findings']==[]
    else:
        with pytest.raises(NetworkError,match='matched'):net.join_rom_functions('game',['getter','tail'],'cut before its return')


@pytest.mark.parametrize('affected',[(),(1,),(1,2)])
def test_revision_keeps_the_complete_previous_safety_fingerprint(game,affected):
    net,_=game;proj=net.project_row('game')
    with net.store.tx() as db:
        db.execute("UPDATE functions SET asm=?,seed=?,best_source=?,matched_source=? WHERE name='normal'",
                   ('assembly\n'*200,'seed\n'*200,'draft\n'*200,'matched\n'*200))
        db.execute("UPDATE functions SET target=NULL WHERE name='padding'")
    rows=[]
    for row in repair._rows(net,proj):
        rows.append({k:v for k,v in row.items() if k not in repair.WORK_COLUMNS} if row['id'] in affected else
                    {**{k:row[k] for k in ('id','name','vram','rom_offset','size','target','relocs','unit','status','matched_source')},
                     'meta':repair._layout_meta(row['meta'])})
    previous=repair._digest([{**dict(proj),'config':json.loads(proj['config'])},rows,
        [list(r) for r in net.store.all('SELECT * FROM symbols WHERE project_id=? ORDER BY name',proj['id'])],
        [list(r) for r in net.store.all('SELECT unit,version,header FROM context_versions WHERE project_id=? ORDER BY version',proj['id'])]])
    assert repair._revision(net,proj,affected)==previous


def bump(net,key='progress_revision'):
    """What saved progress does about every 45 s while agents work (app/saves.py)."""
    with net.store.tx() as db:
        cfg=json.loads(db.execute('SELECT config FROM projects WHERE id=1').fetchone()[0]);cfg[key]=cfg.get(key,0)+1 if key=='progress_revision' else ['x']
        db.execute('UPDATE projects SET config=? WHERE id=1',(json.dumps(cfg),))


def test_revision_ignores_saved_progress_counters_but_not_function_rows_or_build_settings(game):
    net,_=game;proj=net.project_row('game');before=repair._revision(net,proj,[1])
    bump(net);bump(net,'claim_order')
    assert repair._revision(net,net.project_row('game'),[1])==before
    with net.store.tx() as db:db.execute("UPDATE functions SET size=12 WHERE name='normal'")
    assert repair._revision(net,net.project_row('game'),[1])!=before
    with net.store.tx() as db:db.execute("UPDATE functions SET size=8 WHERE name='normal'")
    assert repair._revision(net,net.project_row('game'),[1])==before
    with net.store.tx() as db:
        cfg=json.loads(db.execute('SELECT config FROM projects WHERE id=1').fetchone()[0]);cfg['compiler']['flags']=['-O1']
        db.execute('UPDATE projects SET config=? WHERE id=1',(json.dumps(cfg),))
    assert repair._revision(net,net.project_row('game'),[1])!=before


def test_apply_and_undo_commit_while_saved_progress_moves_during_the_match_check(game,monkeypatch):
    """An N64 game's apply refused six times in a row: saved progress bumped its counter during the 150 s check."""
    net,_=game
    monkeypatch.setattr(net,'regression_test',lambda *args,**kwargs:bump(net) or [])
    result=decide(net,'head','delay_slot')
    assert net._function('head','game')['size']==8
    repair.undo(net,'game',result['key'])
    assert net._function('head','game')['size']==4


def test_apply_reverifies_only_the_matches_that_refer_into_the_changed_extent(game,monkeypatch):
    net,_=game;asked=[]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET relocs=? WHERE name='intact'",(json.dumps([[0,4,0x80001004]]),))
        db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status,matched_source) "
                   "SELECT 1,'elsewhere',vram,rom_offset,size,n_insns,target,?,asm,unit,'matched','C' FROM functions WHERE name='normal'",(json.dumps([[0,4,0x80001010]]),))
    monkeypatch.setattr(net,'regression_test',lambda *args,only=None,**kwargs:asked.append(sorted(f['name'] for f in only)) or [])
    result=decide(net,'head','delay_slot')
    assert asked==[['intact']]
    repair.undo(net,'game',result['key'])
    assert asked[-1]==['intact']


def test_apply_checks_again_when_a_referring_match_changes_during_its_check(game,monkeypatch):
    net,_=game;calls=[]
    with net.store.tx() as db:db.execute("UPDATE functions SET relocs=? WHERE name='intact'",(json.dumps([[0,4,0x80001004]]),))
    def verify(*args,**kwargs):
        calls.append(True)
        if len(calls)==1:
            with net.store.tx() as db:db.execute("UPDATE functions SET matched_source='newer match' WHERE name='intact'")
        return []
    monkeypatch.setattr(net,'regression_test',verify)
    decide(net,'head','delay_slot')
    assert len(calls)==2 and net._function('head','game')['size']==8


def test_discovery_reuses_one_layout_and_image_without_building_discarded_previews(game,monkeypatch):
    net,_=game;proj=net.project_row('game');reads=[]
    image,segments=repair._image(net,proj)
    original_layout=repair._layout_rows
    monkeypatch.setattr(repair,'_layout_rows',lambda *args:reads.append('layout') or original_layout(*args))
    monkeypatch.setattr(repair,'_image',lambda *args:reads.append('image') or (image,segments))
    def unnecessary(*args,**kwargs):pytest.fail('Discovery must not load full rows, hash revisions or build public previews')
    for name in ('preview','_rows','_revision'):monkeypatch.setattr(repair,name,unnecessary)
    result=repair._safe_plans(net,'game',proj,net.console(proj),set(),set(),context=(image,set()))
    assert result and result[0]==('head','head','delay_slot')
    assert reads==['layout','image']


@pytest.mark.parametrize('change',["status='matched'","target=x'12345678'","best_source='new work'"])
def test_preview_refuses_a_piece_changed_while_loading_the_layout(game,monkeypatch,change):
    net,_=game;original=repair._layout_rows
    def changing(*args):
        rows=original(*args)
        with net.store.tx() as db:db.execute('UPDATE functions SET '+change+" WHERE name='head'")
        return rows
    monkeypatch.setattr(repair,'_layout_rows',changing)
    with pytest.raises(NetworkError,match='changed while previewing'):
        repair.preview(net,'game','head','delay_slot')
    assert not net.store.one("SELECT 1 FROM settings WHERE key LIKE 'boundary-repair:%'")


@pytest.mark.parametrize('change',['claim','header','symbol','matched source','image'])
def test_safe_fix_rechecks_inputs_inside_its_commit(game,change):
    net,_=game;original=repair._commit
    worker,_=net.local_agent('late worker')
    def changing(net,proj,plan,*args):
        if change=='image':
            from pathlib import Path
            path=Path(proj['root'])/'rom.z64'
            path.write_bytes(path.read_bytes()[:-4]+b'1234')
        else:
            with net.store.tx() as db:
                if change=='claim':
                    db.execute("INSERT INTO claims VALUES(?,?,?,?)",(plan['pieces'][0]['id'],worker.id,time.time(),time.time()+100))
                elif change=='header':db.execute("UPDATE context_versions SET header='changed'")
                elif change=='symbol':db.execute("UPDATE symbols SET size=size+4 WHERE name='normal'")
                else:db.execute("UPDATE functions SET matched_source='new match' WHERE name='intact'")
        return original(net,proj,plan,*args)
    proj=net.project_row('game');plan=repair.preview(net,'game','head','delay_slot')
    with pytest.raises(NetworkError,match='changed|claimed'):
        changing(net,proj,plan,'head','delay_slot',plan['revision'],plan['image'],repair.SAFE_NOTE['delay_slot'])
    assert net._function('head','game')['size']==4
    assert not repair.audit(net,'game')['history']


@pytest.mark.parametrize('ending',['success','cancel','error'])
def test_safe_fixes_publish_committed_work_after_every_terminal_outcome(game,monkeypatch,ending):
    net,_=game;original=repair._commit;syncs=[];progress=net.progress
    original_sync=progress.sync
    def sync(slug,**kwargs):
        if kwargs.get('force'):syncs.append(slug)
        return original_sync(slug,**kwargs)
    monkeypatch.setattr(progress,'sync',sync)
    class Stopped(Exception):pass
    class Log:
        committed=False
        def __call__(self,line):pass
        def check_cancel(self):
            if self.committed and ending=='cancel':raise Stopped()
    log=Log()
    def commit(*args):
        # Each decision gets its own lookup scope; it does not suppress later checks.
        assert progress.local.deferring
        result=original(*args);log.committed=True
        if ending=='error':raise RuntimeError('failed after commit')
        return result
    monkeypatch.setattr(repair,'_commit',commit)
    if ending=='success':assert repair.apply_safe(net,'game',log)['fixed']
    else:
        with pytest.raises(Stopped if ending=='cancel' else RuntimeError):repair.apply_safe(net,'game',log)
    assert syncs==['game']
    assert not getattr(progress.local,'deferring',False)
    assert net._function('head','game')['size']==8
    assert repair.audit(net,'game')['history']


def test_discovery_checks_stop_between_flagged_entries(game):
    net,_=game
    class Stopped(Exception):pass
    class Log:
        scanning=False
        def __call__(self,line):pass
        def progress(self,value):self.scanning=value['phase']=='Checking flagged entries'
        def check_cancel(self):
            if self.scanning:raise Stopped()
    with pytest.raises(Stopped):repair.apply_safe(net,'game',Log())
    assert not repair.audit(net,'game')['history']


@pytest.mark.parametrize('ending',['success','cancel'])
def test_safe_fixes_check_saved_inputs_per_decision_and_publish_the_final_layout(tmp_path,monkeypatch,ending):
    from decompnet.app import saves
    from decompnet.network import Network
    entries=[]
    for i in range(5):entries.extend([(f'head_{i}',[JR_RA],'open'),(f'tail_{i}',[NOP],'open')])
    net,_=layout(tmp_path,monkeypatch,entries)
    proj=Network._project(net,'game');cfg=dict(net.cfg(proj));cfg['rom']={**cfg['rom'],'sha1':'synthetic'}
    with net.store.tx() as db:db.execute('UPDATE projects SET config=? WHERE id=?',(json.dumps(cfg),proj['id']))
    net.progress.sync('game',force=True)
    checks=[];commits=[];original_sync=net.progress._sync_checked;original_commit=repair._commit
    def sync(*args,**kwargs):
        checks.append(kwargs.get('force',False))
        return original_sync(*args,**kwargs)
    def commit(*args):
        commits.append(len(checks))
        return original_commit(*args)
    monkeypatch.setattr(net.progress,'_sync_checked',sync)
    monkeypatch.setattr(repair,'_commit',commit)
    class Stopped(Exception):pass
    class Log:
        def __call__(self,line):pass
        def check_cancel(self):
            if ending=='cancel' and len(commits)==2:raise Stopped()
    if ending=='cancel':
        with pytest.raises(Stopped):repair.apply_safe(net,'game',Log())
    else:assert len(repair.apply_safe(net,'game',Log())['fixed'])==5
    # Each fix checks the folder anew, but its internal lookups do not repeat the scan.
    assert all(b>a for a,b in zip(commits,commits[1:]))
    assert len(checks)<4*len(commits)+12
    assert checks.count(True)==1  # The forced sync has nested non-forced project lookups.
    folder=saves.default_folder(net,'game')
    saved=json.loads((folder/saves.MANIFEST).read_text())
    live={r['name']:r['size'] for r in net.store.all('SELECT name,size FROM functions')}
    assert {r['name']:r['size'] for r in saved['layout']}==live


@pytest.mark.parametrize('platform',['n64','psx','ps2','psp'])
def test_safe_fix_apply_and_undo_use_each_mips_consoles_byte_order(tmp_path,monkeypatch,platform):
    from decompnet.consoles import get
    from decompnet.network import Network
    console=get(platform)
    net,checked=layout(tmp_path,monkeypatch,[('head',[JR_RA],'open'),('tail',[NOP],'open'),('normal',[JR_RA,NOP],'open')])
    proj=Network._project(net,'game');cfg=dict(net.cfg(proj));cfg.update(platform=platform,big_endian=console.big_endian)
    image=b''.join(w.to_bytes(4,'big' if console.big_endian else 'little') for w in (JR_RA,NOP,JR_RA,NOP))
    (tmp_path/'rom.z64').write_bytes(image)
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?,big_endian=?',(json.dumps(cfg),console.big_endian))
        for row in db.execute('SELECT id,rom_offset,size FROM functions').fetchall():
            db.execute('UPDATE functions SET target=? WHERE id=?',(image[row['rom_offset']:row['rom_offset']+row['size']],row['id']))
    result=repair.apply_safe(net,'game')
    assert len(result['fixed'])==1 and result['remaining']==0 and len(checked)==1
    assert net._function('head','game')['target']==image[:8]
    repair.undo(net,'game',result['fixed'][0]['key'])
    assert net._function('head','game')['size']==4 and net._function('tail','game')['gone_mark'] is None


def test_byte_exact_builtin_sdk_evidence_resolves_nonreturning_assembly_extent():
    import hashlib

    from decompnet import consoles

    target = raw(0x00002021, 0x0c000100, 0)
    proof = {'verified': True, 'kind': 'sdk', 'verification_method': 'builtin-sdk-digest',
             'bytes': len(target), 'target_sha256': hashlib.sha256(target).hexdigest()}
    row = {'status': 'asm', 'target': target, 'meta': json.dumps({'verified_assembly': proof})}
    console = consoles.get('n64')
    assert repair.reason(console, row) is None
    assert repair.reason(console, {**row, 'target': raw(0x00002021, 0x0c000104, 0)})
    row['meta'] = json.dumps({'verified_assembly': proof, 'boundary_tail_review': 'Independent end evidence'})
    assert repair.reason(console, row) == 'Independent end evidence'


@pytest.mark.parametrize('archived',[False,True])
def test_a_call_in_archived_padding_does_not_keep_pieces_apart(tmp_path,monkeypatch,archived):
    """An N64 game's three filler words, archived as padding by a person, held a `jal` into the second piece of a
    function, and Apply safe fixes would never join it: archived words never run."""
    net,_=layout(tmp_path,monkeypatch,[('start',[STEP,STEP],'open'),('rest',[JR_RA,NOP],'open'),
                                       ('filler',[jal(BASE+8),NOP],'open'),('after',[JR_RA,NOP],'open')])
    if archived:
        with net.store.tx() as db:
            db.execute("UPDATE functions SET meta=? WHERE name='filler'",(json.dumps({'gone':True,'boundary_classification':'padding'}),))
    fixed=[(f['flagged'],f['action']) for f in repair.apply_safe(net,'game')['fixed']]
    assert (('start','join_previous') in fixed)==archived


@pytest.mark.parametrize('big_endian', [False, True])
def test_stored_pointer_filter_preserves_exact_aligned_lookup(monkeypatch, big_endian):
    from decompnet.app.boundary_repairs import _pointed_at, _Stored

    order = 'big' if big_endian else 'little'
    image = b''.join(value.to_bytes(4, order) for value in (0x80001234, 0x12345678, 0x8000abcd)) + b'\x80'
    monkeypatch.setattr(_Stored, '_FILTER_AFTER', 1)
    monkeypatch.setattr(_Stored, '_FILTER_MIN_IMAGE', 0)
    stored = _Stored(image, big_endian)
    assert 0x80001234 in stored
    for value in (0x12345678, 0x8000abcd, 0x00123456, 0x80001235):
        assert (value in stored) == _pointed_at(image, big_endian, value)
    assert stored.filter is not None
    # A filter collision must still use the exact, aligned image lookup.
    monkeypatch.setattr(_Stored, '_slot', classmethod(lambda cls, value: 0))
    collision = _Stored(image, big_endian)
    collision._build_filter()
    assert 0x80001234 in collision and 0x80001235 not in collision


def test_stored_pointer_filter_can_cancel_building():
    from decompnet.app.boundary_repairs import _Stored

    def stop():
        raise RuntimeError('stopped')

    stored = _Stored(bytes(256), True, stop)
    with pytest.raises(RuntimeError, match='stopped'):
        stored._build_filter()
    assert stored.filter is None



def test_join_takes_a_piece_cut_into_its_own_unit_beside_an_overlay_at_the_same_addresses(tmp_path,monkeypatch):
    """An N64 game's import cut one function's body after a call into units of their own, while another overlay
    loads at the same addresses: neither may stop a reviewed join."""
    net=RomNetwork(tmp_path/'db',tmp_path)
    body=raw(0x27bdffe8,0xafbf0010,jal(0x80000400),0,0x8fbf0010,0x03e00008,0x27bd0018,0)
    other=raw(0x03e00008,0,0x03e00008,0)
    image=body+other
    (tmp_path/'rom.z64').write_bytes(image)
    cfg={'kind':'rom','platform':'n64','big_endian':True,'gp':0,'rom':{'file':'rom.z64'},
         'compiler':{'toolchain':'gcc-2.7.2-kmc','flags':['-O2']},
         'segments':[{'name':'bank_a','rom_start':0,'rom_end':32,'vram':BASE},
                     {'name':'bank_b','rom_start':32,'rom_end':48,'vram':BASE}]}
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,root,arch,big_endian,config) VALUES(1,'game','Game',?,'mips',1,?)",(str(tmp_path),json.dumps(cfg)))
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at) VALUES(1,1,'',0)")
        for name,offset,size,unit,vram in [('head',0,16,'bank_a',BASE),('tail',16,16,'bank_a_000010_1',BASE+16),
                                           ('overlay',32,8,'bank_b',BASE+8),('overlay2',40,8,'bank_b',BASE+16)]:
            db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status) VALUES(1,?,?,?,?,?,?,'[]','',?,'open')",
                       (name,vram,offset,size,size//4,image[offset:offset+size],unit))
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,?,?,?,'func')",(name,vram,size))
    monkeypatch.setattr(net,'regression_test',lambda *args,**kwargs:[])
    decide(net,'tail','join_previous')
    assert net._function('head','game')['size']==32
    assert net._function('tail','game')['gone_mark'] is not None
    assert net._function('overlay2','game')['gone_mark'] is None


def test_apply_goes_through_while_workers_write_attempts_and_notes(game):
    """Drafts and agents keep scoring the pieces and noting other functions; only layout moves force a new preview."""
    net,_=game
    plan=repair.preview(net,'game','tail','join_previous')
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_score=7,best_source='draft',attempts=attempts+3,last_checked=1 WHERE name IN ('head','tail')")
        db.execute("UPDATE functions SET meta=? WHERE name='normal'",(json.dumps({'note':'agent learned something'}),))
    repair.apply(net,'game','tail','join_previous',plan['revision'],plan['image'],note='Reviewed original flow')
    assert net._function('head','game')['size']==8


@pytest.mark.parametrize('change',["UPDATE functions SET size=12 WHERE name='normal'",
                                   "UPDATE functions SET meta='{\"gone\": true}' WHERE name='normal'",
                                   "UPDATE functions SET meta='{\"boundary_override\": true}' WHERE name='tail'"])
def test_apply_still_refuses_layout_and_decision_changes(game,change):
    net,_=game
    plan=repair.preview(net,'game','tail','join_previous')
    with net.store.tx() as db:db.execute(change)
    with pytest.raises(NetworkError,match='Preview again'):
        repair.apply(net,'game','tail','join_previous',plan['revision'],plan['image'],note='Reviewed original flow')


def test_extend_start_preview_apply_and_undo(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / 'db', tmp_path)
    # 16 bytes of pre-prologue instructions at 0x80001000..0x80001010, then function at 0x80001010..0x80001018.
    image = raw(0x3C0141CC, 0x3421CCCD, 0x44810000, 0x00000000, 0x03E00008, 0x00000000)
    (tmp_path / 'rom.z64').write_bytes(image)
    cfg = {
        'kind': 'rom', 'platform': 'n64', 'big_endian': True, 'gp': 0, 'rom': {'file': 'rom.z64'},
        'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']},
        'segments': [{'name': 'code', 'rom_start': 0, 'rom_end': len(image), 'vram': 0x80001000}],
    }
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,root,arch,big_endian,config) VALUES(1,'game','Game',?,'mips',1,?)",
                   (str(tmp_path), json.dumps(cfg)))
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at) VALUES(1,1,'',0)")
        db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,n_insns,target,relocs,asm,unit,status,best_source,best_score) VALUES(1,'fn',?,?,?,?,?,'[]','','code','open','saved C',50)",
                   (0x80001010, 16, 8, 2, image[16:24]))
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,'fn',?,8,'func')", (0x80001010,))
    monkeypatch.setattr(net, 'regression_test', lambda *a, **k: [])
    before = dict(net._function('fn', 'game'))

    plan = repair.preview(net, 'game', 'fn', 'extend_start', entry=0x80001000)
    assert plan['start'] == 0x80001000 and plan['end'] == 0x80001018 and plan['new_size'] == 24
    result = repair.apply(net, 'game', 'fn', 'extend_start', plan['revision'], plan['image'],
                          note='Include pre-prologue float load', entry=0x80001000)
    after = net._function('fn', 'game')
    assert after['vram'] == 0x80001000 and after['rom_offset'] == 0 and after['size'] == 24
    assert after['target'] == image
    sym = net.store.one("SELECT address, size FROM symbols WHERE name='fn'")
    assert sym['address'] == 0x80001000 and sym['size'] == 24

    repair.undo(net, 'game', result['key'])
    assert dict(net._function('fn', 'game')) == before
    sym = net.store.one("SELECT address, size FROM symbols WHERE name='fn'")
    assert sym['address'] == 0x80001010 and sym['size'] == 8

    with pytest.raises(NetworkError, match='before the current function start'):
        repair.preview(net, 'game', 'fn', 'extend_start', entry=0x80001010)


def _resplit(net, *results):
    """What a reimport of the same image does to these decisions: every function they changed is back as the split
    made it, the pieces they created are gone, and the histories stay."""
    with net.store.tx() as db:
        for result in results:
            history=json.loads(db.execute('SELECT value FROM settings WHERE key=?',(result['key'],)).fetchone()[0])
            for fid in history['created']:
                name=db.execute('SELECT name FROM functions WHERE id=?',(fid,)).fetchone()
                if name:db.execute('DELETE FROM symbols WHERE project_id=1 AND name=?',(name[0],))
                db.execute('DELETE FROM functions WHERE id=?',(fid,))
            for fid,saved in history['before'].items():repair._restore(db,int(fid),saved)
            for symbol in history['symbols']:
                db.execute('UPDATE symbols SET address=?,size=? WHERE project_id=1 AND name=?',(symbol['address'],symbol['size'],symbol['name']))


def test_reimport_makes_reviewed_decisions_again_in_order(game):
    """A reimport splits the game afresh: an end a person moved (and the filler they then set aside) came back as
    one function, and was fixed by hand again (an N64 game's library routines with filler after them)."""
    net,_=game
    cut=decide(net,'normal','adjust',end=0x80001014)
    filler=decide(net,'boundary_tail_80001014','padding')
    _resplit(net,filler,cut)
    assert net._function('normal','game')['size']==8 and not net.store.one("SELECT 1 FROM functions WHERE name='boundary_tail_80001014'")
    lines=[]
    replayed=repair.replay_decisions(net,'game',lines.append)
    assert [r['action'] for r in replayed]==['adjust','padding']
    assert net._function('normal','game')['size']==4
    tail=net.store.one("SELECT * FROM functions WHERE name='boundary_tail_80001014'")
    assert tail['gone_mark'] is not None and tail['target']==bytes(4)
    history=[json.loads(r['value']) for r in net.store.all("SELECT value FROM settings WHERE key LIKE 'boundary-repair:%'")]
    assert sum(h['evidence'].startswith(repair.REPLAY_NOTE) for h in history)==2
    assert any('made again after the reimport' in line for line in lines)
    assert repair.replay_decisions(net,'game',lines.append)==[]  # in effect already: nothing twice


def test_reimport_leaves_undone_and_automatic_decisions_alone(game):
    net,_=game
    undone=decide(net,'normal','adjust',end=0x80001014)
    repair.undo(net,'game',undone['key'])
    padding=decide(net,'padding','padding')
    with net.store.tx() as db:
        history=json.loads(db.execute('SELECT value FROM settings WHERE key=?',(padding['key'],)).fetchone()[0])
        history['automatic']=True  # apply_entry_fixes makes its own again
        db.execute('UPDATE settings SET value=? WHERE key=?',(json.dumps(history),padding['key']))
    _resplit(net,padding)
    assert repair.replay_decisions(net,'game')==[]
    assert net._function('normal','game')['size']==8 and net._function('padding','game')['gone_mark'] is None


def test_reimport_leaves_a_decision_whose_bytes_changed_for_review(game):
    net,_=game
    cut=decide(net,'normal','adjust',end=0x80001014)
    _resplit(net,cut)
    with net.store.tx() as db:db.execute("UPDATE functions SET size=4,target=? WHERE name='normal'",(raw(0x03e00008),))
    assert repair.replay_decisions(net,'game')==[]
    assert net._function('normal','game')['size']==4


def test_a_function_the_split_missed_can_follow_a_matched_one_but_a_matched_one_is_never_cut(tmp_path,monkeypatch):
    getter=[0x3c02800b,0x8c423630,JR_RA,NOP]
    net,_=layout(tmp_path,monkeypatch,[('first',getter,'matched'),('rest',[0x7C000000]*3+getter,'open')])
    with net.store.tx() as db:  # the body after the junk words is in no function
        db.execute("DELETE FROM functions WHERE name='rest'");db.execute("DELETE FROM symbols WHERE name='rest'")
    agent,_=net.local_agent('worker')
    with pytest.raises(NetworkError,match='is matched'):net.split_function(agent,'game','first',f'0x{BASE+8:08X}')  # inside it
    assert net._function('first','game')['size']==16
    assert net.split_function(agent,'game','first',f'0x{BASE+28:08X}').startswith('✅')
    assert net._function(f'func_{BASE+28:08X}','game')['size']==16 and net._function('first','game')['status']=='matched'
