"""The function list's completeness verdict (app/code_coverage.py), counted while a gap audit is recorded."""
import copy

import pytest

from decompnet.app import code_audit_reviews as reviews
from decompnet.app import code_coverage
from decompnet.app.engine import RomNetwork


def _candidate(offset, *, called=False, closed=True, evidence='direct call', size=0x40):
    return dict(rom_offset=offset, vram=0x80000000+offset, gap_start=offset, gap_end=offset+size, extent_bytes=size,
                direct_flow_closed=closed, evidence=evidence,
                incoming=[dict(function='f', kind='call', address=0)] if called else [])


@pytest.mark.parametrize('paged', [False, True])
def test_record_counts_called_frame_and_closed_candidates(tmp_path, monkeypatch, paged):
    net = RomNetwork(tmp_path/'test.db', tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,arch,root,config) VALUES('demo','demo','mips',?,'{}')",
                         (str(tmp_path),)).lastrowid
    if paged:
        monkeypatch.setattr(reviews, 'PAGED_THRESHOLD', 2)
    candidates = [_candidate(0x100, called=True), _candidate(0x200, called=True, closed=False),
                  _candidate(0x300, evidence='frame/return pattern only', closed=False)]
    reviews.record(net, pid, copy.deepcopy({'candidates': candidates, 'gaps': 3}), bytes(0x1000))
    saved = reviews.load(net, pid)['report']['completeness']
    # An unclosed call target is not counted as missing code: its extent isn't known.
    assert saved == {'called': 1, 'frames': 1, 'closed_bytes': 0x40, 'unmapped': 0}


def test_verdict_thresholds():
    v = code_coverage.verdict
    assert v(None, 100, 1000) is None and v({'called': 0, 'frames': 0, 'closed_bytes': 0}, 0, 0) is None
    assert v({'called': 0, 'frames': 0, 'closed_bytes': 0}, 100, 1000)['state'] == 'complete'
    # 90% of the code found is in functions: doubtful; 70%: incomplete
    assert v({'called': 0, 'frames': 0, 'closed_bytes': 111}, 100, 1000)['state'] == 'doubtful'
    assert v({'called': 0, 'frames': 0, 'closed_bytes': 430}, 100, 1000)['state'] == 'incomplete'
    # called targets: at least 3, and 1% of the functions
    assert v({'called': 2, 'frames': 0, 'closed_bytes': 0}, 100, 10**6)['state'] == 'complete'
    assert v({'called': 3, 'frames': 0, 'closed_bytes': 0}, 100, 10**6)['state'] == 'incomplete'
    assert v({'called': 9, 'frames': 0, 'closed_bytes': 0}, 1000, 10**6)['state'] == 'complete'
    # frame-only regions: at least 20, and 2% of the functions
    assert v({'called': 0, 'frames': 20, 'closed_bytes': 0}, 100, 10**6)['state'] == 'doubtful'
    result = v({'called': 5, 'frames': 30, 'closed_bytes': 0}, 100, 10**6)
    assert result['state'] == 'incomplete' and len(result['reasons']) == 2


def test_the_panel_shows_the_verdict():
    from pathlib import Path

    import decompnet
    js = (Path(decompnet.__file__).parent/'app/static/js/coverage-scan.js').read_text()
    assert '${completenessLine(c.completeness)}' in js and 'function completenessLine' in js
