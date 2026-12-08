"""A rebuildable repository's root README: two computers' saves both rewrite its generated blocks, and a pull merged
from either used to stop for manual review on that file alone."""
from decompnet.app import repository_pull_progress as portable
from decompnet.app.save_readme import block


def _readme(progress, port, notes='Build with `python build.py`.\n'):
    return ('# A game (decompilation)\n\n' + block('details', '- **Game:** A game') + '\n'
            + block('progress', progress) + '\n' + block('visuals', '![map](progress/card.svg)') + '\n\n'
            + block('port', port) + '\n\n' + notes)


def test_generated_blocks_merge_and_take_the_merged_counts():
    base = _readme('- 10 matching', '| C | 10 |')
    local = _readme('- 20 matching', '| C | 20 |')
    remote = _readme('- 30 matching', '| C | 30 |', notes='Build with `python build.py`.\n\nThanks to a contributor.\n')
    merged = portable._root_readme([base, local, remote], '- 40 matching')
    assert '- 40 matching' in merged
    assert '| C | 20 |' in merged  # (this computer's port table; its next save rewrites it)
    assert 'Thanks to a contributor.' in merged
    assert merged.count('<!-- decompdecomp:port:start -->') == 1


def test_owner_text_conflict_still_needs_review():
    base = _readme('- 10', '| C |')
    local = _readme('- 20', '| C |', notes='Mine.\n')
    remote = _readme('- 30', '| C |', notes='Theirs.\n')
    assert portable._root_readme([base, local, remote], '- 40') is None


def test_a_block_new_on_both_sides_merges():
    base = _readme('- 10', '| C |').replace(block('port', '| C |') + '\n\n', '')
    local, remote = _readme('- 20', '| C | 1 |'), _readme('- 30', '| C | 2 |')
    merged = portable._root_readme([base, local, remote], '- 40')
    assert '| C | 1 |' in merged and '- 40' in merged


def test_malformed_markers_need_review():
    base = _readme('- 10', '| C |')
    local = base.replace('<!-- decompdecomp:port:end -->', '')
    assert portable._root_readme([base, local, _readme('- 30', '| C |')], '- 40') is None
