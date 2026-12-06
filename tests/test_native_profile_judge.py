"""native_profile_judge.judge_with: the prepass passes' screening compiles linked and scored by the gateway's native judge."""


def test_the_prepass_passes_screen_with_a_native_miss_and_leave_anything_else_to_the_apps_judge(monkeypatch):
    """judge_with (the saved-baseline, relocated-source, saved-draft and draft-restart passes' screening judge, deep_permuter._screen):
    a miss linked and scored by the gateway is taken with its rows and problems, so the lane's Python links nothing for it; an exact
    result, a failure, a decline or no session (detailed None) is the app's judge, which alone can say a C matches."""
    import types

    from decompnet.app import deep_permuter, native_profile_judge
    asked = []
    net = types.SimpleNamespace(_judge_with=lambda proj, fn, toolchain, flags, source: asked.append(source) or (True, 'app', ''))
    fn = {'name': 'f'}
    monkeypatch.setattr(native_profile_judge, 'detailed', lambda net_, fn_, profile, source: {
        'score': 7, 'rows': [('r', 'a', 'b')], 'problems': ['p']} if source == 'miss' else None)
    exact, diff, problems = deep_permuter._screen(net, {}, fn, 'gcc', ['-O2'], 'miss')
    assert (exact, diff.score, diff.rows, problems, asked) == (False, 7, [('r', 'a', 'b')], 'p', [])
    assert deep_permuter._screen(net, {}, fn, 'gcc', ['-O2'], 'exact') == (True, 'app', '') and asked == ['exact']
