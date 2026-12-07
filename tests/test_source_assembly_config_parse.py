"""Checking a project's assembly functions parses its settings once, not once per function (they run under the
project lock, and a game's settings are about 1 MB: 4 ms a parse, so 200 functions held the lock for seconds)."""
import json

from decompnet.app import source_assembly


def test_fingerprints_share_one_parse_of_the_settings(monkeypatch):
    text = json.dumps({'compiler': {'toolchain': 'gcc', 'flags': ['-O2']}, 'rom': {'sha1': 'x'}, 'filler': 'unique-parse-test'})
    proj = {'config': text}
    functions = [{'vram': 0x80000000 + 4 * i, 'size': 8, 'target': b'\0' * 8, 'relocs': '[]', 'name': f'f{i}', 'rom_offset': i}
                 for i in range(50)]
    real, calls = json.loads, []
    monkeypatch.setattr(json, 'loads', lambda s, *a, **k: (calls.append(len(s)), real(s, *a, **k))[1])
    prints = {source_assembly.fingerprint(proj, fn) for fn in functions}
    assert len(prints) == 50
    assert calls.count(len(text)) == 1
