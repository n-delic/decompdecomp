"""The proposal worker sends each candidate as a splice of the request's source; the app gets back exactly what it sent."""
import json
import random

from decompnet.app import proposal_wire

BASE = 'int f(int x) {\n    int y;\n    y = x + 1;\n    return y;\n}\n'


def round_trip(base, candidates, aliases):
    wire = json.loads(json.dumps(proposal_wire.encode(base, candidates, aliases), ensure_ascii=False))
    return proposal_wire.expand(wire)


def test_every_kind_of_edit_comes_back_identical():
    candidates = [(BASE, 'same'), (BASE.replace('x + 1', '1 + x'), 'swap'), ('', 'empty'), ('/* new */\n' + BASE, 'head'),
                  (BASE + 'int g;\n', 'tail'), (BASE[:10], 'cut'), ('totally different', ''), ('int f', 'é ünïcode'),
                  (BASE.replace('y', 'yy'), 'many'), ('xx' + BASE[1:], 'first'), (BASE[:-1], 'last')]
    aliases = [(BASE.replace('x + 1', '1 + x'), ['swap', 'other']), ('', ['empty', 'again'])]
    result = round_trip(BASE, candidates, aliases)
    assert [tuple(pair) for pair in result['candidates']] == candidates
    assert [(text, families) for text, families in result['aliases']] == aliases


def test_repeated_characters_at_the_seam_are_not_counted_twice():
    for base, text in [('aaaa', 'aa'), ('aa', 'aaaa'), ('abab', 'ab'), ('abcabc', 'abc'), ('', 'x'), ('x', '')]:
        prefix, suffix, middle = proposal_wire.splice(base, text)
        assert prefix + suffix <= min(len(base), len(text))
        assert base[:prefix] + middle + base[len(base) - suffix:] == text


def test_random_edits_round_trip():
    rng = random.Random(7)
    for _ in range(500):
        base = ''.join(rng.choice('ab{};\n') for _ in range(rng.randrange(0, 40)))
        texts = []
        for _ in range(5):
            start = rng.randrange(0, len(base) + 1)
            end = rng.randrange(start, len(base) + 1)
            texts.append(base[:start] + ''.join(rng.choice('ab{};\n') for _ in range(rng.randrange(0, 6))) + base[end:])
        candidates = [(text, str(n)) for n, text in enumerate(texts)]
        assert [tuple(pair) for pair in round_trip(base, candidates, [])['candidates']] == candidates


def test_the_wire_form_is_much_smaller_than_the_sources_and_an_old_result_passes_through():
    source = BASE * 100
    candidates = [(source[:n] + 'z' + source[n + 1:], 'edit') for n in range(0, len(source), 97)]
    wire = json.dumps(proposal_wire.encode(source, candidates, [(text, ['edit', 'x']) for text, _ in candidates]))
    assert len(wire) < len(source) * 2
    old = {'candidates': [['a', 'b']], 'aliases': []}
    assert proposal_wire.expand(dict(old)) == old


def test_the_real_worker_sends_splices_and_the_pool_gets_the_same_candidates():
    from decompnet.app import deep_proposals, draft_repairs
    args = ('int f(int x) { int y; y=x+1; return y; }', 'f', 'mips', '', [])
    kwargs = dict(limit=None, header='', tables=[], callees='', entry_scope={})
    labels = draft_repairs.Labels()
    expected = draft_repairs.variants(*args, labels=labels, **kwargs)
    worker = deep_proposals.Worker()
    try:
        request = json.dumps([list(args), kwargs]).encode()
        result = worker.run(request, lambda: None)
    finally:
        worker.close()
    assert expected and [text for text, _ in result['candidates']] == expected
    assert dict((text, family) for text, family in result['candidates'] if family) == dict(labels)
    want = [(text, labels.names(text)) for text in expected if text in labels and len(labels.names(text)) > 1]
    assert [(text, families) for text, families in result['aliases']] == want
