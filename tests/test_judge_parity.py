"""app/judge_parity.py: the Rust judge's scores beside the app's judge's, for deciding when the Rust judge can be the default."""
import json
from types import SimpleNamespace

from decompnet.app import judge_parity


def fake_net(tmp_path, platform='n64'):
    return SimpleNamespace(store=SimpleNamespace(path=str(tmp_path / 'decomp.db')),
                           project_row=lambda slug: {'platform': platform})


def test_agreements_are_counted_per_console_and_disagreements_keep_their_c(tmp_path):
    net = fake_net(tmp_path)
    judge_parity.record(net, slug='game', function='func_a', native=5, app=5, source='int a;')
    judge_parity.record(net, slug='game', function='func_b', native=0, app=12, source='int b;', origin='match')
    judge_parity.record(net, slug='other', function='func_c', native=3, app=3, platform='ps1')
    report = judge_parity.report(net)
    assert (report['compared'], report['agreed'], report['disagreement_count']) == (3, 2, 1)
    assert report['consoles'] == [{'platform': 'n64', 'compared': 2, 'agreed': 1}, {'platform': 'ps1', 'compared': 1, 'agreed': 1}]
    (wrong,) = report['disagreements']
    assert (wrong['function'], wrong['native'], wrong['app'], wrong['source'], wrong['origin']) == ('func_b', 0, 12, 'int b;', 'match')
    lines = [json.loads(line) for line in (tmp_path / judge_parity.NAME).read_text().splitlines()]
    assert 'source' not in lines[0]  # an agreement keeps only the source's hash


def test_a_full_file_is_rotated_and_both_halves_are_read(tmp_path, monkeypatch):
    net = fake_net(tmp_path)
    monkeypatch.setattr(judge_parity, 'MAX_BYTES', 10)
    judge_parity.record(net, slug='game', function='f1', native=1, app=2, source='x')
    judge_parity.record(net, slug='game', function='f2', native=1, app=1)
    assert (tmp_path / (judge_parity.NAME + '.1')).exists()
    assert judge_parity.report(net)['compared'] == 2


def test_a_failed_write_never_reaches_the_search(tmp_path):
    net = SimpleNamespace(store=SimpleNamespace(path=str(tmp_path / 'missing' / 'decomp.db')), project_row=lambda slug: None)
    judge_parity.record(net, slug='game', function='f', native=1, app=2)  # no folder: dropped, no exception
    assert judge_parity.report(net)['compared'] == 0
