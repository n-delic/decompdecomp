"""In-flight metadata before launch is a local wait, never an agent/model failure."""
import sqlite3

import pytest

from decompnet.app import agents
from decompnet.read_cache import ReadPending
from tests.test_agent_audit_followups import setup


def test_repeated_selection_metadata_waits_do_not_start_or_fail_sessions(tmp_path, monkeypatch):
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    reads, waits = [], []
    original = manager._wait
    def wait(s, why, *args, **kwargs):
        waits.append(why)
        return original(s, why, *args, **kwargs)
    monkeypatch.setattr(manager, '_wait', wait)
    def pending(*args):
        reads.append(1)
        if len(reads) == 7:manager.stop(session.id)
        raise ReadPending('Synthetic metadata is in flight')
    monkeypatch.setattr(net, 'selection_counts', pending)
    monkeypatch.setattr(manager, '_run_cli', lambda *args: pytest.fail('pending metadata launched model'))
    manager._run(session)
    assert len(reads) == 7
    assert session.runs == session.restarts == 0
    assert net.store.one('SELECT COUNT(*) FROM helper_sessions')[0] == 0
    assert len(waits) == 6
    assert all('project metadata before the next model request' in why for why in waits)


@pytest.mark.parametrize('stage', ['selection', 'prompt'])
def test_late_cli_preparation_pending_never_reaches_model_process(tmp_path, monkeypatch, stage):
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    _, token = net.local_agent(session.agent_name)
    monkeypatch.setattr(manager, '_preflight_tools', lambda *args, **kwargs: True)
    monkeypatch.setattr(manager, 'prepare_session', lambda *args, **kwargs: None)
    def pending(*args, **kwargs):raise ReadPending('Synthetic metadata is in flight')
    if stage == 'selection':monkeypatch.setattr(net, 'selection_counts', pending)
    else:monkeypatch.setattr(manager, 'prepare_session', pending)
    monkeypatch.setattr(agents.subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('metadata wait launched model'))
    with pytest.raises(agents.StartupMetadataPending):manager._run_cli(session, token, tmp_path)


def test_late_metadata_retries_have_distinct_outcome_without_fast_failure_pause(tmp_path, monkeypatch):
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    calls = []
    def pending(s, *args):
        calls.append(1)
        if len(calls) == 7:manager.stop(s.id)
        raise agents.StartupMetadataPending('Synthetic local metadata wait')
    monkeypatch.setattr(manager, '_run_cli', pending)
    manager._run(session)
    assert len(calls) == 7 and session.restarts == 0
    assert [r[0] for r in net.store.all('SELECT outcome FROM helper_sessions')] == ['metadata_retry'] * 6 + ['stopped']
    assert session.state != 'paused'
    assert not net.store.one("SELECT 1 FROM helper_messages WHERE kind='error' AND text LIKE '%failed%'")


def test_waiting_for_work_while_metadata_is_built_waits_instead_of_killing_the_helper(tmp_path, monkeypatch):
    """A crash report: explaining why a helper waits for work read metadata another thread held, and the uncaught
    ReadPending ended the helper's thread."""
    from types import SimpleNamespace
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    waits, runs = [], []
    original = manager._wait
    def wait(s, why, until, *args, **kwargs):
        waits.append((why, until - __import__('time').time()))
        if len(waits) == 2:manager.stop(s.id)
        return original(s, why, until, *args, **kwargs)
    monkeypatch.setattr(manager, '_wait', wait)
    def run(s, *args):
        runs.append(1)
        s.context_budget = SimpleNamespace(waiting=True, calls=0, chars=0, tool_limit=100, char_limit=100)
        return True
    monkeypatch.setattr(manager, '_run_cli', run)
    def pending(*args, **kwargs):raise ReadPending('Synthetic metadata is in flight')
    monkeypatch.setattr(net, 'selection_wait_reason', pending)
    manager._run(session)
    assert runs and waits
    assert all('project metadata' in why and delay <= 6 for why, delay in waits)
    assert session.state != 'error'


def test_spend_waits_out_pending_metadata_instead_of_failing_the_run(tmp_path, monkeypatch):
    """A crash report: adding a finished session's spend read the project row while another thread built it, and
    the helper's run was reported failed. The spend is kept and added once the row can be read."""
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    real = net.add_spend
    busy = [True]
    def add_spend(*args):
        if busy[0]:raise ReadPending('Synthetic metadata is in flight')
        return real(*args)
    monkeypatch.setattr(net, 'add_spend', add_spend)
    manager.account(session, {'usd': 0.25, 'input': 100})
    manager.account(session, {'usd': 0.5, 'input': 50})
    assert session.usd == 0.75 and not (net.spend('game') or {}).get('usd')
    busy[0] = False
    manager.account(session, {'usd': 1.0, 'input': 10})
    assert net.spend('game') == {'usd': 1.75, 'tokens': 160}
    manager._flush_spend()
    assert net.spend('game') == {'usd': 1.75, 'tokens': 160}


def test_spend_waits_out_a_locked_database_instead_of_failing_the_run(tmp_path, monkeypatch):
    """A crash report: a finished helper's spend met "database is locked" behind another long write, and the helper's
    run was reported failed. The spend is kept and added at the next report."""
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    real = net.add_spend
    locked = [True]
    def add_spend(*args):
        if locked[0]:raise sqlite3.OperationalError('database is locked')
        return real(*args)
    monkeypatch.setattr(net, 'add_spend', add_spend)
    manager.account(session, {'usd': 0.25, 'input': 100})
    assert session.usd == 0.25 and not (net.spend('game') or {}).get('usd')
    locked[0] = False
    manager.account(session, {'usd': 0.5, 'input': 50})
    assert net.spend('game') == {'usd': 0.75, 'tokens': 150}


def test_spend_reports_other_database_faults(tmp_path, monkeypatch):
    net, manager, session, agent = setup(tmp_path, monkeypatch)
    def add_spend(*args):raise sqlite3.OperationalError('no such table: projects')
    monkeypatch.setattr(net, 'add_spend', add_spend)
    with pytest.raises(sqlite3.OperationalError, match='no such table'):
        manager.account(session, {'usd': 0.25, 'input': 100})
