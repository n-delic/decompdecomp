"""The names a function had before are renamed by the app's judge only as identifier tokens outside comments and strings.

tests/golden/alias_mentions.json is the table the gateway's native judge (gateway/src/deep_judge.rs `mentions_alias`) is tested against:
a candidate that names an old name that way is the app's to judge (it renames it first), any other is judged natively. This keeps the
Python side of that table true."""
import json
from pathlib import Path

from decompnet.app import function_names

GOLDEN = json.loads((Path(__file__).parent / 'golden' / 'alias_mentions.json').read_text())


def test_the_app_renames_exactly_the_candidates_the_native_judge_hands_over():
    # an overlay function: its generated name starts with the address alias, which is a different identifier
    fn = {'name': 'func_80028380_overlay_001', 'vram': 0x80028380, 'meta': json.dumps({'naming': {'original_name': 'old_name'}})}
    assert set(GOLDEN['aliases']) == {'func_80028380', 'old_name'}
    for case in GOLDEN['cases']:
        renamed = function_names.canonical_source(fn, case['source']) != case['source']
        assert renamed == case['mentions'], case['source']


def test_the_golden_renamed_source_is_the_apps():
    # gateway/src/deep_judge.rs `rename_aliases` writes the same text, so the native judge judges these candidates itself
    fn = {'name': GOLDEN['name'], 'vram': 0x80028380, 'meta': json.dumps({'naming': {'original_name': 'old_name'}})}
    for case in GOLDEN['cases']:
        assert function_names.canonical_source(fn, case['source']) == case['renamed'], case['source']
