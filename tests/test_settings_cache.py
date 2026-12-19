"""project.settings: parsed settings kept by their text, least recently read first out."""
import json

from decompnet import project


def _fresh(monkeypatch, kept=3, kept_bytes=10**9):
    from collections import OrderedDict
    monkeypatch.setattr(project, '_settings', OrderedDict())
    monkeypatch.setattr(project, '_settings_bytes', 0)
    monkeypatch.setattr(project, 'SETTINGS_KEPT', kept)
    monkeypatch.setattr(project, 'SETTINGS_KEPT_BYTES', kept_bytes)


def _text(n):
    return json.dumps({'project': n, 'pad': 'x' * 50})


def test_a_hot_project_stays_parsed_while_others_pass_through(monkeypatch):
    """First in, first out evicted the busiest project's settings every few reads of other projects: a home with 299
    projects parsed settings again on nearly every read."""
    _fresh(monkeypatch, kept=3)
    parsed = []
    real = json.loads
    monkeypatch.setattr(project.json, 'loads', lambda text: parsed.append(text) or real(text))
    hot = _text('hot')
    first = project.settings(hot)
    for n in range(10):
        project.settings(_text(n))
        assert project.settings(hot) is first  # read again between the others: never parsed again
    assert parsed.count(hot) == 1
    assert len(project._settings) == 3


def test_the_cache_is_bounded_by_bytes(monkeypatch):
    size = len(_text(0))
    _fresh(monkeypatch, kept=100, kept_bytes=size * 2)
    for n in range(5):
        project.settings(_text(n))
    assert list(project._settings) == [_text(3), _text(4)]
    assert project._settings_bytes == size * 2


def test_one_version_larger_than_the_budget_is_still_kept(monkeypatch):
    _fresh(monkeypatch, kept=100, kept_bytes=1)
    big = _text('big')
    assert project.settings(big) is project.settings(big)
