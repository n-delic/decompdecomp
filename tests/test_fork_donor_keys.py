"""An imported donor with none of the wanted fingerprints is not read: its fingerprints' keys are kept in its own
database (Twins.fork_keys), so a donor search needn't parse each donor's twins.json and build to find that out."""

import pytest

from decompnet.app import shared_reuse
from decompnet.app.twins import Job, Print
from tests.test_similar_matches import pair as pair_fixture

pair = pytest.fixture(pair_fixture.__wrapped__)


def imported(pair, monkeypatch, prints):
    """The fixture's `source` game as an imported project whose fingerprints are `prints`; the reads are counted."""
    with pair.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.kind','fork') WHERE id=1")
        db.execute("INSERT INTO functions(id,project_id,name,unit,status) VALUES(10,1,'unfinished','u','open')")
    reads = []

    def fork_prints(proj, **kwargs):
        reads.append(kwargs)
        return dict(prints)
    monkeypatch.setattr(pair.twins, '_fork_prints', fork_prints)
    return pair.project_row('source'), reads


def test_the_keys_are_read_once_and_kept_in_the_donors_database(pair, monkeypatch):
    donor, reads = imported(pair, monkeypatch, {1: Print('done', [], 32), 10: Print('open', [], 32)})
    assert pair.twins.fork_keys(donor) == (frozenset({'done'}), frozenset({'open'}))
    assert pair.twins.fork_keys(donor) == (frozenset({'done'}), frozenset({'open'})) and len(reads) == 1
    pair.twins._fork_keys.clear()  # another process: an Autopilot worker starts with nothing in memory
    assert pair.twins.fork_keys(donor) == (frozenset({'done'}), frozenset({'open'})) and len(reads) == 1
    assert pair.twins.fork_shares(donor, {'done': [2]}) and not pair.twins.fork_shares(donor, {'open': [2]})
    assert pair.twins.fork_shares(donor, {'open': [2]}, matched=False, others=True)
    assert not pair.twins.fork_shares(donor, {'else': [2]}, others=True)


def test_a_function_that_changes_status_is_read_again(pair, monkeypatch):
    donor, reads = imported(pair, monkeypatch, {1: Print('done', [], 32), 10: Print('open', [], 32)})
    assert not pair.twins.fork_shares(donor, {'open': [2]})
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE id=10")
    assert pair.twins.fork_shares(donor, {'open': [2]}) and len(reads) == 2


def test_hand_written_assembly_is_no_donor_and_an_unbuilt_function_keeps_the_donor(pair, monkeypatch):
    donor, _ = imported(pair, monkeypatch, {1: Print('done', [], 32, asm='a cache loop'), 10: Print('open', [], 32)})
    assert pair.twins.fork_keys(donor) == (frozenset(), frozenset({'open'}))
    donor, _ = imported_again(pair, monkeypatch, {10: Print('open', [], 32)})
    # The matched function has no fingerprint (its object isn't built): what it would share isn't known.
    assert pair.twins.fork_keys(donor) == (None, frozenset({'open'}))
    assert pair.twins.fork_shares(donor, {'else': [2]}) and not pair.twins.fork_shares(donor, {'else': [2]}, matched=False, others=True)


def imported_again(pair, monkeypatch, prints):
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET name='renamed' WHERE id=10")  # a change: the kept keys are stale
    reads = []
    monkeypatch.setattr(pair.twins, '_fork_prints', lambda proj, **kwargs: reads.append(kwargs) or dict(prints))
    return pair.project_row('source'), reads


def test_fingerprints_that_cannot_be_read_keep_the_donor(pair, monkeypatch):
    from decompnet.network import NetworkError
    donor, _ = imported(pair, monkeypatch, {})

    def unreadable(proj, **kwargs):
        raise NetworkError('objdiff.json not found: set the project up first')
    monkeypatch.setattr(pair.twins, '_fork_prints', unreadable)
    assert pair.twins.fork_keys(donor) is None and pair.twins.fork_shares(donor, {'else': [2]})


def test_a_donor_search_does_not_open_an_imported_donor_that_shares_nothing(pair, monkeypatch):
    donor, reads = imported(pair, monkeypatch, {1: Print('done', [], 32), 10: Print('open', [], 32)})
    proj = pair.project_row('destination')
    opened = []

    class Opened(Exception):
        pass

    def get(slug):
        opened.append(slug)
        raise Opened
    monkeypatch.setattr(pair.forks, 'get', get)
    mine = {2: Print('else', [], 32)}
    assert pair.twins._fork_to_rom(None, proj, donor, {'else': [2]}, mine, Job()) == 0
    assert opened == [] and len(reads) == 1  # (the one read that made the keys)
    with pytest.raises(Opened):  # a shared fingerprint: read as before
        pair.twins._fork_to_rom(None, proj, donor, {'done': [2]}, {2: Print('done', [], 32)}, Job())
    manual = Job()
    manual.cross_exhaustive = True  # a manual search also looks inside merged functions: every donor is read
    with pytest.raises(Opened):
        pair.twins._fork_to_rom(None, proj, donor, {'else': [2]}, mine, manual)


def test_shared_code_detection_skips_an_imported_donor_that_shares_nothing(pair, monkeypatch):
    donor, reads = imported(pair, monkeypatch, {1: Print('done', [], 32), 10: Print('open', [], 32)})
    monkeypatch.setattr(pair.twins, 'prints', lambda p: {2: Print('else', [], 32)} if p['id'] == 2 else pytest.fail(
        'an imported donor that shares nothing was read'))
    proj = pair.project_row('destination')
    assert shared_reuse.discover(pair.twins, proj, matched_only=True, donors=[donor])['detected'] == 0
    assert len(reads) == 1 and reads[0] == {}  # only the keys were made
    monkeypatch.setattr(pair.twins, 'prints', lambda p: {2: Print('done', [], 32)})
    assert shared_reuse.discover(pair.twins, proj, matched_only=True, donors=[donor])['detected'] == 1
    assert reads[-1].get('matched_only') is True
