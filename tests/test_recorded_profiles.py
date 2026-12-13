"""A match whose settings lost the compiler it matched with gets it back from its own record (recorded_profiles).
An N64 racing game had 37 libultra matches made with KMC GCC -O2 judged under the SN default after their range
went, and one failing recheck stopped the project's automatic boundary fixes."""
import json
from types import SimpleNamespace

import pytest

from decompnet import match_bundle
from decompnet.app import recorded_profiles
from decompnet.app.engine import RomNetwork
from decompnet.project import compiler_for

KMC = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-O2']}


@pytest.fixture
def net(tmp_path, monkeypatch):
    n = RomNetwork(tmp_path / 'app.db', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'sn-n64-272-0001', 'flags': ['-O1'], 'timeout': 20}}
    with n.store.tx() as db:
        db.execute(match_bundle.SCHEMA)
        pid = db.execute('INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)',
                         ('demo', 'Demo', str(tmp_path), json.dumps(cfg))).lastrowid
        for i, name in enumerate(('lost', 'kept', 'neither')):
            fid = db.execute('INSERT INTO functions(project_id,name,vram,rom_offset,size,status,matched_source,best_source,best_score) '
                             'VALUES(?,?,?,?,?,?,?,?,?)', (pid, name, 0x80001000 + i * 16, 0x1000 + i * 16, 16, 'matched',
                                                           f'int {name}(void){{return 1;}}', f'int {name}(void){{return 1;}}', 0)).lastrowid
            attempt = db.execute('INSERT INTO attempts(function_id,score,compiled,source,created_at) VALUES(?,?,?,?,?)',
                                 (fid, 0, 1, 'x', 0)).lastrowid
            db.execute('INSERT INTO verified_matches(function_id,attempt_id,details,source,header) VALUES(?,?,?,?,?)',
                       (fid, attempt, json.dumps({'verdict': 'exact', 'compiler': KMC}), 'x', ''))

    def judge(proj, fn, toolchain, flags, source):
        # 'lost' matches only with KMC; 'kept' with either; 'neither' with neither
        ok = fn['name'] == 'kept' or (fn['name'] == 'lost' and toolchain == KMC['toolchain'])
        return ok, SimpleNamespace(score=0 if ok else 500), ''
    monkeypatch.setattr(n, '_judge_with', judge)
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    return n


def test_a_match_that_only_its_recorded_compiler_reproduces_gets_it_back(net):
    assert [r['name'] for r, _ in recorded_profiles.differing(net, net.project_row('demo'))] == ['lost', 'kept', 'neither']
    assert recorded_profiles.restore(net, 'demo', log=lambda _: None) == 1
    cfg = net.cfg(net.project_row('demo'))
    lost, kept, neither = (dict(net._function(n, 'demo')) for n in ('lost', 'kept', 'neither'))
    assert compiler_for(cfg, lost['vram'], lost)['toolchain'] == KMC['toolchain']
    # what today's settings already reproduce, and what no compiler does, keep their settings
    assert compiler_for(cfg, kept['vram'], kept)['toolchain'] == 'sn-n64-272-0001'
    assert compiler_for(cfg, neither['vram'], neither)['toolchain'] == 'sn-n64-272-0001'
    assert not cfg.get('compiler_ranges')  # one function's profile, never a range
    assert recorded_profiles.restore(net, 'demo', log=lambda _: None) == 0  # idempotent
