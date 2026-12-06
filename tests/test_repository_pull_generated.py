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


def test_merge_rebuild_links_a_library_call_by_itself(tmp_path, monkeypatch):
    """An incoming match calling sqrtf links only by itself: the merge rebuilds it matching-only, not refuses."""
    import hashlib
    import json

    from decompnet.app import repository_pull_rebuild as rebuild
    from decompnet.app import repository_sync
    image = b'game'
    stage = tmp_path/'stage'
    (stage/'build').mkdir(parents=True)
    (stage/'build.py').write_text('def normalize_entry(): pass\n')
    (stage/'game.z64').write_bytes(image)
    fn = {'name': 'f', 'seg': 'game', 'vram': 0x80000000}
    manifest = {'functions': [dict(fn)], 'image': 'game.z64', 'output': 'build/out.z64',
                'sha1': hashlib.sha1(image).hexdigest()}
    (stage/'build.json').write_text(json.dumps(manifest))
    rollbacks = {'f': {'path': 'src/game/f.c', 'function': fn, 'app_name': 'f'}}
    monkeypatch.setattr(repository_sync, 'copy_checkout', lambda root, stage: None)
    monkeypatch.setattr(repository_sync, 'integrate',
                        lambda *a, **k: (manifest, {}, set(), [], [], rollbacks))
    runs = []

    def command(stage, argv, report):
        entry = json.loads((stage/'build.json').read_text())['functions'][0]
        runs.append(entry.get('entry_only'))
        if not entry.get('entry_only'):
            return 1, ('error: /tools/mips-ps2-decompals-ld -EB ... exited with 1\n'
                       "ld: build/src/game/f.o: in function `f':\n(.text+0x28): undefined reference to `sqrtf'\n")
        (stage/'build/out.z64').write_bytes(image)
        return 0, ''
    monkeypatch.setattr(repository_sync, 'command', command)

    class Report:
        def __call__(self, text): pass
        def progress(self, value): pass
    rebuild._verify(tmp_path, stage, {}, None, None, Report())
    assert runs == [None, True]
