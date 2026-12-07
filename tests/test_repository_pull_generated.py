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


def test_merge_rebuild_links_an_incoming_match_by_itself(tmp_path, monkeypatch):
    """A match the merge took from origin is already in build.json and in no rollback: one calling __umoddi3 stopped
    a whole N64 pull. It is built matching-only too, and build.json goes into the merge."""
    import hashlib
    import json

    from decompnet.app import repository_pull_rebuild as rebuild
    from decompnet.app import repository_sync
    image = b'game'
    stage = tmp_path/'stage'
    (stage/'build').mkdir(parents=True)
    (stage/'build.py').write_text('def normalize_entry(): pass\n')
    (stage/'game.z64').write_bytes(image)
    manifest = {'functions': [{'name': 'g', 'seg': 'main', 'vram': 0x80000000, 'c': 'src/main/g.c', 'own': {}}],
                'image': 'game.z64', 'output': 'build/out.z64', 'sha1': hashlib.sha1(image).hexdigest()}
    (stage/'build.json').write_text(json.dumps(manifest))
    monkeypatch.setattr(repository_sync, 'copy_checkout', lambda root, stage: None)
    monkeypatch.setattr(repository_sync, 'integrate', lambda *a, **k: (manifest, {}, set(), [], [], {}))
    runs = []

    def command(stage, argv, report):
        entry = json.loads((stage/'build.json').read_text())['functions'][0]
        runs.append(entry.get('entry_only'))
        if not entry.get('entry_only'):
            return 1, ('error: /tools/mips-ps2-decompals-ld -EB ... exited with 1\n'
                       "ld: build/src/main/g.o: in function `g':\n(.text+0x50): undefined reference to `__umoddi3'\n")
        (stage/'build/out.z64').write_bytes(image)
        return 0, ''
    monkeypatch.setattr(repository_sync, 'command', command)

    class Report:
        def __call__(self, text): pass
        def progress(self, value): pass
    files = rebuild._verify(tmp_path, stage, {}, None, None, Report())
    assert runs == [None, True]
    assert json.loads(files['build.json'])['functions'][0]['entry_only'] is True


def test_verified_merge_replaces_uncommitted_generated_files(tmp_path):
    """The last build sync leaves build.json and the ByteMatch workflow uncommitted; a verified merge rebuilt them, so
    applying it replaces those copies instead of stopping (an N64 pull that had rebuilt the game stopped there).
    Hand edits elsewhere still stop it."""
    import subprocess

    import pytest

    from decompnet.app import repository_pull
    from decompnet.network import NetworkError
    root = tmp_path/'repo'
    root.mkdir()

    def run(*args):
        return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()
    run('init', '-q', '-b', 'main')
    run('config', 'user.email', 't@t')
    run('config', 'user.name', 't')
    (root/'build.json').write_text('{"v": 1}\n')
    (root/'notes.c').write_text('int a;\n')
    run('add', '.')
    run('commit', '-qm', 'base')
    head = run('rev-parse', 'HEAD')
    (root/'build.json').write_text('{"v": 2}\n')
    (root/'notes.c').write_text('int b;\n')
    run('commit', '-qam', 'merged')
    merged = run('rev-parse', 'HEAD')
    run('reset', '-q', '--hard', head)
    (root/'build.json').write_text('{"v": "local sync"}\n')
    logs = []
    repository_pull._apply_tree(root, head, merged, logs.append, regenerated=True)
    assert run('rev-parse', 'HEAD') == merged and (root/'build.json').read_text() == '{"v": 2}\n'

    run('reset', '-q', '--hard', head)
    (root/'notes.c').write_text('int mine;\n')
    with pytest.raises(NetworkError, match='notes.c'):
        repository_pull._apply_tree(root, head, merged, logs.append, regenerated=True)


def test_an_older_origin_export_is_covered_only_when_every_match_is_here(tmp_path):
    """Origin's older export that local matches no longer install into is merged keeping the local tree only when
    every function it builds from C is matched here at the same address."""
    import json
    import subprocess
    root = tmp_path/'repo'
    root.mkdir()

    def run(*args):
        return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()
    run('init', '-q', '-b', 'main')
    run('config', 'user.email', 't@t')
    run('config', 'user.name', 't')
    functions = [{'name': 'a', 'vram': 0x80000000, 'c': 'src/a.c'}, {'name': 'b', 'vram': 0x80000010},
                 {'name': 'c', 'vram': 0x80000020, 'c': 'src/c.c'}]
    (root/'build.json').write_text(json.dumps({'functions': functions}))
    run('add', '.')
    run('commit', '-qm', 'origin')
    target = run('rev-parse', 'HEAD')

    class Store:
        def __init__(self, rows): self.rows = rows
        def all(self, sql, *args): return [{'vram': vram} for vram in self.rows]

    class Net:
        def __init__(self, rows): self.store = Store(rows)
        def project_store(self, project): return self.store
    proj = {'id': 1}
    assert generated.covered(Net([0x80000000, 0x80000020, 0x80000040]), proj, root, target)
    assert not generated.covered(Net([0x80000000]), proj, root, target)
