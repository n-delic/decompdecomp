"""tools/deep_search_parity.py: the pure parts of the Python-against-Rust deep search benchmark (sampling, comparing, reporting)."""
import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('deep_search_parity', Path(__file__).resolve().parent.parent / 'tools' / 'deep_search_parity.py')
parity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parity)


def row(name, size, score):
    return {'name': name, 'size': size, 'best_score': score}


def run(best=None, matched=False, tested=100, wall=10.0, log=(), families=(), error=None):
    return {'best_score': best, 'matched': matched, 'tested': tested, 'wall': wall, 'log': list(log), 'families': list(families),
            **({'error': error} if error else {})}


def test_buckets_put_a_value_in_the_first_bound_it_does_not_exceed():
    assert [parity.bucket(value, (20, 60)) for value in (0, 20, 21, 60, 61, 10 ** 6)] == [0, 0, 1, 1, 2, 2]


def test_the_sample_is_stable_and_spread_over_every_stratum():
    rows = [row(f'f{index}', 40 + 7 * index, 1 + index) for index in range(400)] + [row('tiny-hard', 60, 9000), row('huge-near', 1500, 3)]
    first = parity.stratified_sample(rows, 40, seed=3)
    assert first == parity.stratified_sample(list(reversed(rows)), 40, seed=3)  # the input order does not matter
    assert first != parity.stratified_sample(rows, 40, seed=4)
    assert len(first) == 40 and len({entry['name'] for entry in first}) == 40
    strata = {(parity.bucket(entry['best_score'], parity.SCORE_BUCKETS), parity.bucket(entry['size'], parity.SIZE_BUCKETS)) for entry in first}
    assert len(strata) >= 8  # round-robin over the strata: the big strata do not crowd the rare ones out
    names = {entry['name'] for entry in first}
    assert 'tiny-hard' in names and 'huge-near' in names


def test_a_sample_larger_than_the_rows_is_all_of_them():
    rows = [row('a', 100, 5), row('b', 300, 50)]
    assert {entry['name'] for entry in parity.stratified_sample(rows, 10)} == {'a', 'b'}
    assert parity.stratified_sample([], 5) == []


def test_a_match_beats_any_score_and_a_lower_score_beats_a_higher_one():
    assert parity.rank(run(matched=True, best=0)) < parity.rank(run(best=1)) < parity.rank(run(best=2)) < parity.rank(run(best=None))
    assert parity.rank(run(error='boom')) == parity.rank(run(best=None))  # an errored run found nothing
    late = run(error='late sync')
    late['state_after_error'] = {'status': 'open', 'best_score': 77}  # the search ended and left its answer in the database
    assert parity.outcome(late) == (False, 77, 0) and parity.rank(late) == (1, 77)
    assert parity.rank(None) == parity.rank(run(best=None))


def test_the_worst_rust_run_decides_the_verdict_and_disagreeing_runs_are_nondeterministic():
    python = run(best=100)
    assert parity.classify(python, [run(best=100), run(best=100)]) == {
        'verdict': 'equal', 'nondeterministic': False, 'python': (1, 100), 'rust_worst': (1, 100), 'rust_best': (1, 100)}
    assert parity.classify(python, [run(best=50), run(best=50)])['verdict'] == 'better'
    sometimes = parity.classify(python, [run(best=50), run(best=100)])
    assert sometimes['verdict'] == 'equal' and sometimes['nondeterministic'] is True
    miss = parity.classify(python, [run(best=50), run(best=300)])
    assert miss['verdict'] == 'worse' and miss['nondeterministic'] is True  # it sometimes misses what Python finds
    assert parity.classify(python, [run(matched=True, best=0), run(best=100)])['verdict'] == 'equal'
    assert parity.classify(python, [])['verdict'] == 'no-rust-run'
    assert parity.classify(run(matched=True), [run(best=1)])['verdict'] == 'worse'


def test_a_run_that_was_searched_by_python_is_a_fallback():
    assert parity.fell_back(run(log=['Search engine: Python (this gateway build has no Rust search (deep-permute)).']))
    assert parity.fell_back(run(log=['Search engine: Rust (...)', 'The Rust search is not used for this function (x); searching in Python.']))
    assert not parity.fell_back(run(log=["Search engine: Rust (decomp-repair's search engine; native judge, 2 workers)."]))
    assert not parity.fell_back(run())


def test_the_families_that_won_are_the_ones_the_runs_own_records_credit():
    families = [{'family': 'a', 'improved': 2}, {'family': 'b', 'improved': 0, 'matched': 0}, {'family': 'c', 'improved': 0, 'matched': 1}]
    assert parity.families_that_won(run(families=families)) == ['a', 'c']
    assert parity.families_that_won(None) == []


def functions():
    return {
        'same': {'size': 100, 'start': 30, 'python': run(best=10, tested=300, wall=20), 'rust': [run(best=10, tested=300, wall=4), run(best=10, tested=300, wall=5)]},
        'worse': {'size': 400, 'start': 90, 'python': run(best=0, matched=True, tested=80, wall=10,
                                                         families=[{'family': 'switch_x', 'improved': 1, 'matched': 1}]),
                  'rust': [run(best=20, tested=300, wall=5), run(best=20, tested=300, wall=5, log=['Search engine: Python (x).'])]},
        'better': {'size': 200, 'start': 60, 'python': run(best=40, wall=30, tested=200), 'rust': [run(best=0, matched=True, tested=50, wall=3), run(best=40, tested=300, wall=3)]},
    }


def test_the_summary_counts_matches_verdicts_fallbacks_nondeterminism_and_missed_families():
    summary = parity.summarise(functions())
    assert summary['functions'] == 3 and summary['python_matched'] == 1
    assert summary['rust_matched_in_any_run'] == 1 and summary['rust_matched_in_every_run'] == 0
    assert summary['verdicts'] == {'equal': 2, 'worse': 1}
    assert summary['worse'] == ['worse'] and summary['rust_runs'] == 6 and summary['rust_fallbacks_to_python'] == 1
    assert summary['nondeterministic'] == 1  # the function whose Rust runs differ (matched in one, 40 in the other)
    assert summary['families_python_won_where_rust_is_worse'] == {'switch_x': 1}
    assert summary['median_wall_python'] == 20 and summary['median_wall_rust'] == 4.5
    assert summary['candidates_per_second_rust'] > summary['candidates_per_second_python']


def test_the_summary_of_nothing_is_empty_not_an_error():
    summary = parity.summarise({})
    assert summary['functions'] == 0 and summary['worse'] == [] and summary['median_wall_python'] is None


def test_the_markdown_lists_worse_functions_by_size_and_score_and_names_the_missed_families():
    summary = parity.summarise(functions())
    text = parity.markdown(summary, functions(), skipped={'no native judge plan': 2})
    assert text.startswith('# Deep search parity') and 'skipped' in text and 'no native judge plan' in text
    assert '## Where Rust is worse' in text and '| worse | 400 | 90 | matched | 20 (300), 20 (300) |' in text
    assert '- switch_x: 1' in text
    json.dumps(summary)  # the JSON report is the same numbers


def test_the_gateways_own_account_of_who_judged_is_read_from_its_last_summary_line():
    text = ("deep judge: delegated to the app's judge: a name the function had before\n"
            "deep judge: native 5 judged here, 1 rejected by the source check, 2 did not compile, 7 judged by the app (could be kept: 0, declined: 7), 0 disagreements\n"
            "deep judge: native 120 judged here, 0 rejected by the source check, 4 did not compile, 0 judged by the app (could be kept: 1, declined: 0), 0 disagreements\n")
    assert parity.judge_share(text) == {'native': 120, 'app': 0, 'did_not_compile': 4, 'rejected': 0}
    assert parity.judge_share('nothing here') is None and parity.judge_share(None) is None


def test_the_summary_counts_which_judge_scored_the_rust_runs_candidates():
    data = functions()
    data['same']['rust'][0]['judge'] = {'native': 90, 'app': 10, 'did_not_compile': 0, 'rejected': 0}
    data['same']['rust'][1]['judge'] = {'native': 100, 'app': 0, 'did_not_compile': 0, 'rejected': 0}
    data['worse']['rust'][0]['judge'] = {'native': 0, 'app': 199, 'did_not_compile': 0, 'rejected': 0}
    summary = parity.summarise(data)
    assert summary['candidates_judged_natively'] == 190 and summary['candidates_judged_by_the_app'] == 209
    assert summary['functions_judged_mostly_by_the_app'] == ['worse']
    assert 'were judged natively' in parity.markdown(summary, data)


def test_the_reasons_the_native_judge_declined_candidates_are_counted():
    text = ("deep judge: delegated to the app's judge: a name the function had before\n" * 3
            + "deep judge: delegated to the app's judge: C++ names in the object\n"
            + "deep judge: native 0 judged here, 0 rejected by the source check, 0 did not compile, 4 judged by the app\n")
    assert parity.delegated_reasons(text) == {'a name the function had before': 3, 'C++ names in the object': 1}
    assert parity.delegated_reasons('') == {}


def test_a_runs_wall_time_is_split_into_setup_first_moves_the_child_and_what_follows():
    timed = [(20.0, 'Searching f: 1 minutes, up to 300 compiled candidates.'), (41.0, 'Profile probe: 6 per-function profile(s)'),
             (32.0, 'Pre-search profile checks: 31 compile(s) scored by the native judge.'),
             (35.2, 'Search engine: Rust (decomp-repair\'s search engine; native judge, 2 workers).'), (40.0, 'Rust search: 1 tried'),
             (83.4, 'Current candidate families finished: 204 candidates tested by the Rust search. Verified improvements are saved immediately.')]
    assert parity.time_breakdown(timed, 88.0) == {'setup': 20.0, 'search': 68.0, 'wall': 88.0, 'first_moves': 15.2, 'child': 48.2, 'after': 4.6}
    # a run that never reached the child (the Python search, or a refusal) has no split of the search
    assert parity.time_breakdown([(15.0, 'Searching f: 1 minutes'), (16.0, 'Search engine: Python (DECOMP_RUST_PERMUTER=off).')], 72.0) == {
        'setup': 15.0, 'search': 57.0, 'wall': 72.0, 'first_moves': None, 'child': None, 'after': None}
    # a child that never closed (a crash) still shows where it started
    assert parity.time_breakdown(timed[:5], 70.0)['child'] is None
