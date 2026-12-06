from decompnet.app import repository_pull_generated as generated


def test_local_asm_is_reused_only_for_the_same_split(tmp_path):
    """asm/ is ignored by Git: a merge that took origin's splat.yaml must extract it again, not reuse this computer's
    (an N64 game's merge stopped on a .s named as the other computer named it)."""
    root, merged = tmp_path/'root', tmp_path/'merged'
    root.mkdir()
    merged.mkdir()
    assert generated._same_split(root, merged)  # no splat.yaml: nothing to compare
    (root/'splat.yaml').write_text('segments: [main]\n')
    (merged/'splat.yaml').write_text('segments: [main]\n')
    assert generated._same_split(root, merged)
    (merged/'splat.yaml').write_text('segments: [main, raw_slot_04]\n')
    assert not generated._same_split(root, merged)
