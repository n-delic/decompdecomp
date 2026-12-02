"""Critical-path reductions retain durable completions and synchronization guards."""
import pytest

from decompnet.app import draft_reports, restore_effects, trial_bookkeeping
from decompnet.app.engine import RomNetwork
from tests.test_loading import tiny_game


def test_receipts_batch_advisory_updates_but_completed_receipt_flushes(tmp_path):
    net=RomNetwork(tmp_path/'db',tmp_path);tiny_game(net)
    fn=net.store.one('SELECT id,project_id FROM functions LIMIT 1')
    with trial_bookkeeping.scope():
        draft_reports.save(net,fn['id'],{'failures':['diagnostic']},project_id=fn['project_id'])
        assert not net.store.one('SELECT 1 FROM settings WHERE key=?',draft_reports.PREFIX+str(fn['id']))
        receipt=draft_reports.read(net,fn['id'],project_id=fn['project_id'])
        assert receipt['failures']==['diagnostic']
        receipt['failures'].append('not saved')
        assert draft_reports.read(net,fn['id'],project_id=fn['project_id'])['failures']==['diagnostic']
        draft_reports.save(net,fn['id'],{'complete':True},project_id=fn['project_id'])
        assert net.store.one('SELECT 1 FROM settings WHERE key=?',draft_reports.PREFIX+str(fn['id']))
    assert draft_reports.read(net,fn['id'],project_id=fn['project_id'])['complete']


def test_streaming_followups_are_queued_and_retained_on_stop(monkeypatch):
    net=object();queued=[]
    monkeypatch.setattr(restore_effects,'_queue',lambda net,pid,pending:queued.append((pid,pending)))
    with pytest.raises(RuntimeError):
        with restore_effects.streaming(net):
            assert restore_effects.defer(net,{'id':1,'slug':'game'},2,matched=True)
            assert queued and queued[0][1]['incremental']
            assert restore_effects.defer(net,{'id':1,'slug':'game'},3,matched=False)
            raise RuntimeError('stopped')
    assert any(3 in pending['improved'] for _,pending in queued)


def test_scoped_autopilot_trial_keeps_revision_guard_without_file_sync(tmp_path,monkeypatch):
    net=RomNetwork(tmp_path/'db',tmp_path);tiny_game(net)
    proj=net.project_row('game');fn=net.store.one('SELECT id FROM functions LIMIT 1')
    agent,_=net.local_agent('autopilot')
    monkeypatch.setattr(net.progress,'sync',lambda *a,**kw:pytest.fail('Trial must not synchronize the entire project'))
    from decompnet.app.engine.autopilot import AutopilotMixin
    def work(*args):
        net.progress.check_result()
        return 'skip'
    monkeypatch.setattr(AutopilotMixin,'_autopilot_one_work',work)
    assert net._autopilot_one(agent,proj,fn['id'])=='skip'


def test_lane_batches_receipts_and_ignores_identical_snapshots(tmp_path):
    net = RomNetwork(tmp_path/'db', tmp_path)
    tiny_game(net)
    fn = net.store.one('SELECT id,project_id FROM functions LIMIT 1')
    receipt = {'complete': True, 'trials': 2}
    with trial_bookkeeping.scope():
        draft_reports.save(net, fn['id'], {'trials': 1}, project_id=fn['project_id'], batch_complete=True)
        draft_reports.save(net, fn['id'], receipt, project_id=fn['project_id'], batch_complete=True)
        assert trial_bookkeeping.current().statement_count == 1
        assert not net.store.one('SELECT 1 FROM settings WHERE key=?', draft_reports.PREFIX+str(fn['id']))
    saved = draft_reports.read(net, fn['id'], project_id=fn['project_id'])
    assert saved['complete'] and saved['trials'] == 2
    draft_reports.save(net, fn['id'], receipt, project_id=fn['project_id'])
    assert draft_reports.read(net, fn['id'], project_id=fn['project_id']) == saved


def test_replayed_draft_receipt_skips_claim_and_compile(tmp_path, monkeypatch):
    from decompnet.app.engine.autopilot import _draft_pipeline

    net = RomNetwork(tmp_path/'db', tmp_path)
    proj = tiny_game(net)
    fn = net.store.one('SELECT * FROM functions LIMIT 1')
    ctx = net._context(proj['id'], fn['unit'])
    monkeypatch.setattr(net, '_draft_plan', lambda *args, **kwargs: ('plan', 'compiler', ''))
    monkeypatch.setattr(net, '_jtbl_asm', lambda *args: ())
    draft_reports.save(net, fn['id'], {'key': draft_reports.key('plan', ctx['header'], '', fn),
                                       'complete': True, 'scored': True}, project_id=proj['id'])
    agent, _ = net.local_agent('autopilot')
    monkeypatch.setattr(net.store, 'tx', lambda *args, **kwargs: pytest.fail('replay wrote to SQLite'))
    monkeypatch.setattr(net, '_compile', lambda *args: pytest.fail('replay compiled the saved inputs'))
    token = _draft_pipeline.set(True)
    try:
        assert net._autopilot_one_work(agent, proj, fn['id']) == 'skip'
    finally:
        _draft_pipeline.reset(token)
