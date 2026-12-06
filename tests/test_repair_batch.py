"""app/repair_batch.py: the declared repairs of a draft pass answered by the Rust library in one call, with the same
per-stage checks (repair_generation.call) as before and the same children as `registry.run`."""

import pytest

from decompnet.app import library_registry, repair_batch, repair_generation

SOURCE = """int helper(int a);
int f(int a, int b) {
    int x;
    x = a + b;
    if (x > 3) {
        helper(x);
    }
    return x * 2;
}
"""


class Fake:
    def __init__(self, module, needs=('source', 'name')):
        self.module, self.needs = module, needs

    def function(self):
        def variants(source, name):
            return []
        variants.__module__ = f'decomprepair.{self.module}'
        return variants

    def arguments(self, context):
        return {key: context[key] for key in self.needs}


@pytest.fixture
def fake_library(monkeypatch):
    seen = []
    monkeypatch.setattr(repair_batch, 'available', lambda: True)

    def run_many(requests, threads=repair_batch.THREADS):
        seen.append(requests)
        out = []
        for request in requests:
            module = request['module']
            if module == 'broken':
                out.append({'tag': None, 'error': 'x', 'kind': 'handed_back'})
            else:
                out.append({'tag': None, 'children': [{'family': f'fam_{module}', 'source': f'// {module}'}]})
        return out

    monkeypatch.setattr(repair_batch, 'run_many', run_many)
    return seen


CONTEXT = dict(source='int f(){}', name='f')


def test_served_repairs_carry_the_stage_identity_of_their_own_function(fake_library):
    repairs = [Fake(name) for name in ('a', 'b', 'c', 'd', 'broken')]
    served = repair_batch.serve(repairs, CONTEXT)
    assert set(served) == {'a', 'b', 'c', 'd'}  # the one the library handed back is the caller's to run in Python
    stage = served['a']
    own = repairs[0].function()
    assert (stage.__module__, stage.__qualname__) == (own.__module__, own.__qualname__)
    assert repair_generation.call(stage, **repairs[0].arguments(CONTEXT)) == [('fam_a', '// a')]
    assert fake_library[0][0] == {'module': 'a', 'context': {'source': 'int f(){}', 'name': 'f'}}


def test_a_batch_is_not_made_for_a_handful_or_without_the_library(fake_library, monkeypatch):
    assert repair_batch.serve([Fake('a'), Fake('b')], CONTEXT) == {} and fake_library == []
    monkeypatch.setattr(repair_batch, 'available', lambda: False)
    assert repair_batch.serve([Fake(name) for name in 'abcdef'], CONTEXT) == {}


def test_stages_this_session_would_not_run_are_not_sent(fake_library):
    repairs = [Fake(name) for name in ('a', 'b', 'c', 'd', 'e')]
    skipped = repairs[1].function()
    token = repair_generation.SKIP_STAGES.set(frozenset({skipped.__module__ + '.' + skipped.__qualname__}))
    try:
        served = repair_batch.serve(repairs, CONTEXT)
    finally:
        repair_generation.SKIP_STAGES.reset(token)
    assert 'b' not in served and {request['module'] for request in fake_library[0]} == {'a', 'c', 'd', 'e'}


def test_a_failed_call_serves_nothing(monkeypatch):
    monkeypatch.setattr(repair_batch, 'available', lambda: True)
    monkeypatch.setattr(repair_batch, 'run_many', lambda *a, **k: None)
    assert repair_batch.serve([Fake(name) for name in 'abcde'], CONTEXT) == {}


def test_the_switch_turns_it_off(monkeypatch):
    monkeypatch.setenv('DECOMP_REPAIR_BATCH', '0')
    monkeypatch.setattr(repair_batch, '_STATE', {})
    assert repair_batch.available() is False


def test_the_library_answers_like_registry_run():
    """With the real library installed: every declared draft repair it serves gives the children `registry.run` gives."""
    from decomprepair import registry
    monkey = pytest.MonkeyPatch()
    monkey.setattr(repair_batch, '_STATE', {})
    try:
        if not repair_batch.available():
            pytest.skip('no Rust repair library installed in the decomprepair package')
        context = library_registry.draft_context(SOURCE, 'f', 'int helper(int a);', 'mips', '', ())
        repairs = library_registry.runnable('draft', 'mips')
        served = repair_batch.serve(repairs, context)
        assert len(served) > 100
        different = []
        for repair in repairs:
            if repair.module in served:
                want = registry.pairs(repair, repair.function()(**repair.arguments(context)))
                if want != served[repair.module]():
                    different.append(repair.module)
        assert different == []
    finally:
        monkey.undo()


def test_shared_body_sends_each_context_once_in_order():
    source, header = 'int f(void) { return 0; }', 'int g(void);'
    requests = [
        {'module': 'a', 'context': {'source': source, 'name': 'f'}},
        {'module': 'b', 'context': {'source': source, 'name': 'f', 'header': header}},
        {'module': 'c', 'context': {'name': 'f', 'source': source}},
        {'module': 'd', 'context': {'source': source, 'name': 'f', 'flags': ['-O2']}},
        {'module': 'e', 'context': {'source': source, 'name': 'f', 'flags': ['-O2']}},
    ]
    body = repair_batch.shared_body(requests)
    assert [r['context'] for r in body['requests']] == [0, 1, 0, 2, 2]
    assert [r['module'] for r in body['requests']] == ['a', 'b', 'c', 'd', 'e']
    assert body['contexts'][1] == {'source': source, 'name': 'f', 'header': header}


def test_an_older_library_is_asked_with_the_plain_array(monkeypatch):
    """A library without the shared form answers it with an error object: the batch asks again with the array, and keeps doing so."""
    sent = []

    def fake_call(run, free, payload, threads):
        sent.append('shared' if isinstance(payload, dict) else 'array')
        if isinstance(payload, dict):
            return {'error': 'the requests are a JSON array of objects', 'kind': 'request'}
        return [{'children': []} for _ in payload]

    monkeypatch.setattr(repair_batch, '_STATE', {'call': (None, None)})
    monkeypatch.setattr(repair_batch, '_call', fake_call)
    requests = [{'module': 'a', 'context': CONTEXT}] * 2
    assert repair_batch.run_many(requests) == [{'children': []}] * 2
    assert repair_batch.run_many(requests) == [{'children': []}] * 2
    assert sent == ['shared', 'array', 'array']
