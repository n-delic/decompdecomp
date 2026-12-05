"""The compiler preflight's probes judged by the gateway (`deep-judge-score` with `"detail": true`) inside a deep search's native session:
a miss comes back with its difference rows and link problems, and anything else (exact, failed, an older gateway) is the app's judge.
A stand-in gateway speaks the protocol, so no compiler is needed."""
import stat
import sys

import pytest

from decompnet.app import deep_judge_plan, matching_preflight, native_profile_judge

FAKE = r'''#!{python}
import json, sys
if "--help" in sys.argv:
    print("usage: decomp-mcp-gateway deep-judge-score --plan-per-line {usage}")
    sys.exit(0)
for line in sys.stdin:
    job = json.loads(line)
    if "exact" in job["source"]:
        reply = {{"result": "scored", "score": 0, "exact": True}}
    elif "broken" in job["source"]:
        reply = {{"result": "failed"}}
    else:
        reply = {{"result": "scored", "score": 7, "exact": False}}
        if job.get("detail"):
            reply["rows"] = [["r", "lw $a0, 0($v0)", "lw $a1, 0($v0)"], ["bad"]]
            reply["problems"] = ["`D_1` is not a known symbol. Use the name the assembly shows."]
    print(json.dumps(reply), flush=True)
'''
PROFILE = ('gcc-2.7.2-kmc', ['-O2'])
FN = {'name': 'f0', 'vram': None, 'meta': '{}'}


class Net:
    def __init__(self):
        self.app_judged = []

    def _judge_with(self, proj, fn, toolchain, flags, source):
        self.app_judged.append(source)
        return True, None, ''


def _gateway(tmp_path, usage):
    script = tmp_path / 'gateway'
    script.write_text(FAKE.format(python=sys.executable, usage=usage))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


@pytest.fixture
def patched(tmp_path, monkeypatch):
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda net, slug, name, profile=None: ('/plans/ok.json', tmp_path))
    monkeypatch.setattr('decompnet.app.compiler_flags.known', lambda net, toolchain, flags: None)
    native_profile_judge._PROBED.clear()
    yield
    native_profile_judge._PROBED.clear()


def _session(net, monkeypatch, script):
    monkeypatch.setattr(native_profile_judge, 'wanted', lambda net, slug: script)
    return native_profile_judge.session(net, 'game', 'f0')


def test_a_miss_comes_with_rows_and_link_problems_and_the_rest_goes_to_the_app(tmp_path, monkeypatch, patched):
    net = Net()
    with _session(net, monkeypatch, _gateway(tmp_path, '--detail')):
        exact, diff, problems = matching_preflight._judge(net, {}, FN, *PROFILE, 'int f0(void) { return 1; }')
        assert not exact and diff.score == 7 and not diff.bytes_match
        assert diff.rows == [('r', 'lw $a0, 0($v0)', 'lw $a1, 0($v0)')]  # a malformed row is dropped
        assert 'is not a known symbol' in problems
        assert net.app_judged == []
        for source in ('exact', 'broken'):  # an exact result and a compile failure are the app's judge, as before
            assert matching_preflight._judge(net, {}, FN, *PROFILE, source)[0] is True
        assert net.app_judged == ['exact', 'broken']


def test_an_older_gateway_or_no_session_keeps_the_apps_judge(tmp_path, monkeypatch, patched):
    net = Net()
    matching_preflight._judge(net, {}, FN, *PROFILE, 'int a;')
    with _session(net, monkeypatch, _gateway(tmp_path, '')):
        matching_preflight._judge(net, {}, FN, *PROFILE, 'int b;')
    assert net.app_judged == ['int a;', 'int b;']


def test_the_request_asks_for_detail_only_when_the_preflight_wants_it(tmp_path, monkeypatch, patched):
    net = Net()
    with _session(net, monkeypatch, _gateway(tmp_path, '--detail')) as scorer:
        assert native_profile_judge.score(net, FN, {'toolchain': PROFILE[0], 'flags': PROFILE[1]}, 'int a;') == 7
        assert scorer.scored == 1
