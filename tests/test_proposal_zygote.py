"""Proposal workers forked from the warm zygote (app/proposal_zygote.py) instead of started one by one."""
import json
import os
import subprocess
import sys
import tempfile
import time

import pytest

from decompnet.app import deep_proposals, proposal_zygote

pytestmark = pytest.mark.skipif(not proposal_zygote.enabled(), reason='workers are started here (Windows or systemd)')
REQUEST = json.dumps([['int f(void){return 0;}', 'f', 'mips', '', []], {}]).encode()


def _ready(timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (process := proposal_zygote.spawn({})) is not None:
            process.kill()
            return
        time.sleep(.1)
    pytest.fail('the proposal zygote never answered')


def test_forked_worker_answers_like_a_started_one():
    _ready()
    worker = deep_proposals.Worker()
    try:
        assert isinstance(worker.process, proposal_zygote.Forked)
        result = worker.run(REQUEST, lambda: None)
        assert 'candidates' in result and 'error' not in result
        again = worker.run(REQUEST, lambda: None)  # (the same worker serves the next request)
        assert again['candidates'] == result['candidates']
    finally:
        worker.close()
    assert worker.process.wait(timeout=5) is not None


def test_a_worker_that_dies_is_reported_as_stopped():
    _ready()
    worker = deep_proposals.Worker()
    worker.process.kill()
    with pytest.raises(deep_proposals.WorkerStopped):
        worker.run(REQUEST, lambda: None)
    assert worker.how_it_ended().startswith('ended')


def test_turned_off_starts_workers(monkeypatch):
    monkeypatch.setenv('DECOMP_PROPOSAL_FORK', '0')
    monkeypatch.delenv(proposal_zygote.ENV, raising=False)
    monkeypatch.setattr(proposal_zygote, '_owned', None)
    assert proposal_zygote.address() is None and proposal_zygote.spawn({}) is None


def test_a_missing_zygote_starts_workers(monkeypatch, tmp_path):
    monkeypatch.setenv(proposal_zygote.ENV, str(tmp_path / 'gone'))
    assert proposal_zygote.spawn({}) is None


def test_the_zygote_ends_with_its_owner():
    path = os.path.join(tempfile.mkdtemp(prefix='dd-pz-', dir='/tmp'), 's')  # (tmp_path is too long for a socket)
    zygote = subprocess.Popen([sys.executable, '-m', 'decompnet.app.proposal_zygote', path], stdin=subprocess.PIPE,
                              env={**os.environ, 'DECOMP_PROPOSAL_WORKER': '1'})
    try:
        end = time.monotonic() + 60
        while not os.path.exists(path) and time.monotonic() < end:
            time.sleep(.1)
        assert os.path.exists(path)
        zygote.stdin.close()
        assert zygote.wait(timeout=10) == 0
        assert not os.path.exists(path)
    finally:
        if zygote.poll() is None:
            zygote.kill()
