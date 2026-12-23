"""A library's static helper judged in one unit with its callers at IDO's -O3 (app/library_units.py). Homemade C."""
import json
from types import SimpleNamespace

import pytest

from decompnet.app import call_evidence, deep_profiles, library_units, profile_probe

FILE = '''typedef struct { unsigned char *at; int ticks; } Reader;
static int number(Reader *r);
static unsigned char byte(Reader *r);
extern int G;
int first(Reader *r) {
    int n = number(r); /* byte(r) */
    r->ticks += n;
    return byte(r) + n;
}
int second(Reader *r) {
    return number(r) + 1;
}
int unrelated(Reader *r) {
    return byte(r) + byte(r);
}
static unsigned char byte(Reader *r) { return *r->at++; }
static int number(Reader *r) {
    int c = *r->at++;
    int v = c;
    if (c & 0x80) {
        v &= 0x7f;
        do {
            c = *r->at++;
            v = (v << 7) + (c & 0x7f);
        } while (c & 0x80);
    }
    return v;
}
'''
FN = {'id': 1, 'name': 'func_80001000', 'vram': 0x80001000, 'n_insns': 19, 'status': 'open', 'best_score': 15, 'unit': 'u'}
PROJ = {'id': 1, 'slug': 'p', 'root': '/nowhere', 'arch': 'mips'}
OWN = {'toolchain': 'ido-7.1', 'flags': ['-g3', '-O2', '-mips2', '-G', '0', '-woff', '649']}


def caller(name, status='asm', source=None, path='src/audio/reader.c', build='2.0I/libultra'):
    port = {'ultralib': path, 'build': build} if path else None
    return {'name': name, 'status': status, 'matched_source': source,
            'meta': json.dumps({'verified_assembly': {'port_source': port} if port else {}})}


@pytest.fixture
def library(monkeypatch):
    monkeypatch.setattr(library_units, '_preprocessed', lambda folder, path, build: FILE)
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: True)

    def callers(*rows, total=None):
        monkeypatch.setattr(call_evidence, '_caller_rows', lambda net, proj, fn: (list(rows), total or len(rows)))
    return callers


def test_the_helper_is_the_static_function_every_caller_shares():
    assert library_units.shared_helpers(FILE, {'first', 'second'}) == ['number']  # (byte: only first calls it)
    assert library_units.shared_helpers(FILE, {'second'}) == []                   # (one call would be inlined)
    assert library_units.shared_helpers(FILE, {'first', 'missing'}) == []


def test_the_librarys_own_file_is_the_evidence_with_the_projects_name_on_the_helper(library):
    library(caller('first'), caller('second'))
    text, = library_units.evidence(None, PROJ, FN)
    assert 'static int func_80001000(Reader *r) {' in text and 'func_80001000(r) + 1' in text
    assert 'number' not in text and 'unrelated' not in text


@pytest.mark.parametrize('rows,total', [
    ([caller('first'), caller('second', path=None)], None),                    # nothing says what its C is
    ([caller('first'), caller('second', path='src/audio/other.c')], None),     # two files are two units
    ([caller('first'), caller('second', build='2.0L/libultra')], None),
    ([caller('first'), caller('second')], 3),                                  # a caller the project has no row for
    ([caller(n) for n in 'abcd'], None),                                       # more than the judge accepts
    ([], None),
])
def test_without_every_callers_c_there_is_no_unit(library, rows, total):
    library(*rows, total=total)
    assert library_units.evidence(None, PROJ, FN) == []


def test_matched_callers_give_their_own_c(library):
    library(caller('a', 'matched', 'int a(int x) { return func_80001000(x); }', path=None),
            caller('b', 'matched', 'int b(int x) { return func_80001000(x); }', path=None))
    text, = library_units.evidence(None, PROJ, FN)
    assert 'int a(' in text and 'int b(' in text


def test_the_profiles_are_ido_at_o3(monkeypatch):
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: True)
    assert library_units.profiles(OWN) == [
        {'toolchain': tid, 'flags': ['-O3', '-mips2', '-G', '0', '-woff', '649']} for tid in ('ido-7.1', 'ido-5.3')]
    # a game built at -mips1 still links a -mips2 library: that first, its own flags after
    one = library_units.profiles({'toolchain': 'ido-5.3', 'flags': ['-O1', '-mips1', '-G', '0']})
    assert [(p['toolchain'], p['flags']) for p in one[:2]] == [
        ('ido-5.3', ['-O3', '-mips2', '-G', '0']), ('ido-5.3', ['-O3', '-mips1', '-G', '0'])]
    # a GCC game links the library SGI built
    gcc = library_units.profiles({'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2', '-mips3']})
    assert [p['toolchain'] for p in gcc] == ['ido-5.3', 'ido-7.1'] and '-mips3' not in gcc[0]['flags']
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: False)
    assert library_units.profiles(OWN) == []


class Search:
    def __init__(self, limit=20):
        self.net, self.limit, self.tested, self.lines = None, limit, 0, []

    def log(self, line):
        self.lines.append(line)

    def check(self):
        pass


def test_only_a_unit_whose_every_body_is_exact_is_handed_over(monkeypatch):
    """The entry is exact under both compilers, a caller under one: a pair the judge refuses ends the whole pass."""
    tried, applied = [], []
    pairs = [('unit a', {'toolchain': 'ido-7.1', 'flags': ['-O3']}), ('unit a', {'toolchain': 'ido-5.3', 'flags': ['-O3']}),
             ('unit b', {'toolchain': 'ido-5.3', 'flags': ['-O3']})]
    monkeypatch.setattr(library_units, 'trials', lambda *a: pairs)

    def accepted(net, proj, fn, unit, profile, header):
        tried.append((unit, profile['toolchain']))
        return profile['toolchain'] == 'ido-5.3'
    monkeypatch.setattr(library_units, 'accepted', accepted)

    def probe(search, agent, proj, fn, source, profile, **kwargs):
        applied.append((source, profile['toolchain'], kwargs['review_variants']))
        return 0
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    assert library_units.run(Search(), None, PROJ, FN, 'C', '', OWN) is True
    assert tried == [('unit a', 'ido-7.1'), ('unit a', 'ido-5.3')]
    assert applied == [('unit a', 'ido-5.3', False)]
    tried.clear()
    assert library_units.run(Search(limit=2), None, PROJ, FN, 'C', '', OWN) is False and not tried


def test_a_fault_in_the_evidence_never_stops_the_search_but_a_stop_does(monkeypatch):
    def broken(*a):
        raise KeyError('meta')
    monkeypatch.setattr(library_units, 'trials', broken)
    assert library_units.run(Search(), None, PROJ, FN, 'C', '', OWN) is False

    class Stopped(Exception):
        pass
    search = Search()

    def stop():
        raise Stopped
    search.check = stop
    monkeypatch.setattr(library_units, 'trials', lambda *a: [('u', {'toolchain': 'ido-5.3', 'flags': []})])
    with pytest.raises(Stopped):
        library_units.run(search, None, PROJ, FN, 'C', '', OWN)


def test_the_probe_judges_the_units_before_its_finished_mark(monkeypatch):
    from decompnet import consoles
    from decompnet.app import project_activity
    monkeypatch.setattr(profile_probe, 'supported', lambda net, proj: True)
    monkeypatch.setattr(project_activity, 'active', lambda net, slug: True)
    monkeypatch.setattr(consoles, 'of', lambda cfg: None)
    monkeypatch.setattr(profile_probe, 'gather', lambda *a: profile_probe.Facts(own=OWN, header='H'))
    monkeypatch.setattr(profile_probe, 'finished', lambda *a: pytest.fail('the finished mark was read first'))
    given = []
    monkeypatch.setattr(library_units, 'run', lambda *a: given.append(a[4:]) or True)
    search = SimpleNamespace(net=SimpleNamespace(cfg=lambda proj: {}))
    assert profile_probe.run(search, None, PROJ, FN, 'C') is True
    assert given == [('C', 'H', OWN)]


def test_an_installed_library_without_the_repair_is_asked_nothing(monkeypatch):
    monkeypatch.setattr(library_units, 'available', lambda: False)
    monkeypatch.setattr(library_units, 'evidence', lambda *a: pytest.fail('no repair would read it'))
    monkeypatch.setattr(library_units, 'saved_units', lambda *a: [])
    monkeypatch.setattr(library_units, 'neighbour_trials', lambda *a: [])
    assert library_units.trials(None, PROJ, FN, 'C', '', OWN) == []


@pytest.mark.parametrize('toolchain', ['ido-5.3', 'ido-7.1'])
def test_the_unit_takes_its_registers_from_the_callers_at_o3(tmp_path, toolchain):
    """The compiler behaviour itself: the helper alone goes on to $t0/$t1 in its loop, in the unit it starts over at $t6."""
    if not library_units._ready(toolchain):
        pytest.skip(f'{toolchain} is not installed')
    if not library_units.available():
        pytest.skip('the installed decomprepair has no static_helper_caller_unit')
    from decompnet import compiler, scoring
    from decompnet.elfobj import extract_function
    from decompnet.project import compiler_config
    from decomprepair import registry
    helper = FILE[FILE.index('static int number(Reader *r) {'):].replace('static ', '').replace('number', FN['name'])
    alone = FILE[:FILE.index('static int number(Reader *r);')] + helper
    text = library_units.only(FILE, {'first', 'second'}).replace('number', FN['name'])
    unit = registry.run(library_units.MODULE, source=alone, name=FN['name'], header='', callees=text)[0][1]
    listings = []
    for source in (alone, unit):
        profile = {'toolchain': toolchain, 'flags': ['-O3', *library_units.DEFAULT_FLAGS]}
        result = compiler.compile_source(compiler_config(tmp_path, {'compiler': profile}), '', source)
        assert result.ok, result.log
        listings.append(scoring.asm_text(extract_function(result.obj, FN['name'])))
    assert '$t0' in listings[0] and '$t0' not in listings[1]


EXPORTS = '''float _ldexpf(float x, int e) { return x * e; }
float _frexpf(float x, int *e) { *e = 1; return x; }
int alParam(int x) { return x + 1; }
static float rate(float x) { int e; return _ldexpf(_frexpf(x, &e), e) + rate2(x); }
int caller(float x) { return (int)rate(x) + (int)rate(x + 1); }
'''


def test_an_exported_function_the_kept_ones_call_is_a_prototype_or_a_static_body_never_dropped():
    both = library_units.only_variants(EXPORTS, {'caller'})
    assert len(both) == 4 and all('alParam' not in text for text in both)   # unused: rightly dropped
    assert len(set(both)) == 4
    for text in both:   # each used export is declared before its use, by a prototype or by its own body
        assert ('float _ldexpf(float x, int e);' in text) != ('static float _ldexpf(float x, int e) {' in text)
        assert ('float _frexpf(float x, int *e);' in text) != ('static float _frexpf(float x, int *e) {' in text)
    assert library_units.only(EXPORTS, {'caller'}) == both[0] and 'static float _ldexpf' not in both[0]


def test_a_file_with_nothing_dropped_that_is_used_has_one_text():
    assert library_units.only_variants(FILE, {'first', 'second'}) == [library_units.only(FILE, {'first', 'second'})]


def test_the_other_static_helpers_take_the_names_the_game_calls_them_by(monkeypatch):
    """The unit's `jal`s that agree in place with the game's copy of the caller name the helper, and so on down."""
    from decompnet import compiler, elfobj, project
    from decompnet.app import predecessor_context

    def jal(address):
        return (0x0C000000 | address >> 2 & 0x3FFFFFF).to_bytes(4, 'big')

    found = {'caller': (1, 0, 16), '_pull': (1, 16, 12), '_rate': (1, 28, 8)}
    rows = {'caller': {'name': 'caller', 'vram': 0x80000000, 'size': 16, 'code': (b'\0' * 4 + jal(0x80000010)).ljust(16, b'\0')},
            0x80000010: {'name': 'func_80000010', 'vram': 0x80000010, 'size': 12, 'code': (b'\0' * 4 + jal(0x8000001C)).ljust(12, b'\0')},
            0x8000001C: {'name': 'func_8000001C', 'vram': 0x8000001C, 'size': 8, 'code': bytes(8)}}
    bodies = {'caller': [elfobj.Reloc(4, 4, '_pull', 0)], '_pull': [elfobj.Reloc(4, 4, '.text', 0)], '_rate': []}
    codes = {'caller': b'\0' * 4 + (0x0C000000 | 16 >> 2).to_bytes(4, 'big') + bytes(8),
             '_pull': b'\0' * 4 + (0x0C000000 | 28 >> 2).to_bytes(4, 'big') + bytes(4), '_rate': bytes(8)}
    monkeypatch.setattr(compiler, 'compile_source', lambda cfg, header, unit: SimpleNamespace(ok=True, obj=b'obj'))
    monkeypatch.setattr(project, 'compiler_config', lambda root, config: {})
    monkeypatch.setattr(predecessor_context, 'entries', lambda obj: found)
    monkeypatch.setattr(predecessor_context, 'named_row', lambda net, proj, name: rows.get(name) if name == 'caller' else None)
    monkeypatch.setattr(elfobj, 'extract_function', lambda obj, name: SimpleNamespace(
        code=codes[name], relocs=bodies[name], big_endian=True))
    by_vram = {r['vram']: r for r in rows.values()}
    store = SimpleNamespace(one=lambda sql, pid, vram: by_vram.get(vram))
    net = SimpleNamespace(project_store=lambda pid: store, _rom_target=lambda row: SimpleNamespace(code=row['code']))
    unit = 'static int _rate(void){return 1;} static int _pull(void){return _rate();} int caller(void){return _pull();}'
    fn = {'name': 'func_8000001C'}
    named = library_units.named_unit(net, {'id': 1, 'root': '/x'}, fn, unit, {}, '')
    assert named == ('static int func_8000001C(void){return 1;} static int func_80000010(void){return func_8000001C();} '
                     'int caller(void){return func_80000010();}')


def test_a_files_level_is_told_by_its_folder():
    assert library_units.file_level('src/io/pimgr.c') == ('-O1', '-mips2')
    assert library_units.file_level('src/os/seteventmesg.c') == ('-O1', '-mips2')
    assert library_units.file_level('src/gu/mtxcatf.c') == ('-O2', '-mips2')
    assert library_units.file_level('src/audio/seq.c') == ('-O3', '-mips2')
    assert library_units.file_level('src/libc/ldiv.c') == ('-O3', '-mips2')
    assert library_units.file_level('src/io/motor.c') == ('-O2', '-mips1')


def _row(vram, ultralib=None, build='2.0I/libgultra_rom'):
    port = {'ultralib': ultralib, 'build': build} if ultralib else None
    return {'vram': vram, 'meta': json.dumps({'verified_assembly': {'port_source': port} if port else {}})}


def test_the_nearest_detected_neighbours_name_the_files_an_open_function_may_belong_to():
    rows = [_row(0x80001100, 'src/io/a.c'), _row(0x80000F00), _row(0x80001040, 'src/io/b.c'), _row(0x80001080, 'src/io/a.c'),
            _row(0x80000800, 'src/os/c.c')]
    asked = []
    store = SimpleNamespace(all=lambda sql, *args: asked.append(args) or rows)
    net = SimpleNamespace(project_store=lambda pid: store)
    got = library_units.neighbour_files(net, PROJ, {**FN, 'vram': 0x80001000, 'id': 7})
    assert got == [('src/io/b.c', '2.0I/libgultra_rom'), ('src/io/a.c', '2.0I/libgultra_rom')]   # (nearest first, capped, one each)
    assert asked[0][1:3] == (0x80001000 - library_units.NEIGHBOUR_REACH, 0x80001000 + library_units.NEIGHBOUR_REACH)


def test_without_callers_each_same_sized_function_of_the_neighbours_file_is_a_unit(monkeypatch):
    from decompnet import compiler, project
    from decompnet.app import predecessor_context
    text = 'int g;\nint alpha(int x) { return x; }\nstatic int beta(int x) { return x + g; }\nint gamma(int x) { return x - 1; }\n'
    monkeypatch.setattr(library_units, '_preprocessed', lambda folder, path, build: text)
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: toolchain == 'ido-5.3')
    monkeypatch.setattr(library_units, 'neighbour_files', lambda net, proj, fn: [('src/gu/x.c', '2.0I/libgultra_rom')])
    monkeypatch.setattr(project, 'compiler_config', lambda root, cfg: cfg)
    seen = []
    monkeypatch.setattr(compiler, 'compile_source', lambda cfg, header, source: seen.append(cfg) or SimpleNamespace(ok=True, obj=b'o'))
    monkeypatch.setattr(predecessor_context, 'entries',
                        lambda obj: {'alpha': (1, 0, 8), 'beta': (1, 8, 16), 'gamma': (1, 24, 16), 'other': (1, 40, 16)})
    fn = {**FN, 'n_insns': 4}   # 16 bytes: beta and gamma
    units = library_units.neighbour_trials(None, PROJ, fn, '')
    profile = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips2', *library_units.LIBRARY_FLAGS]}
    assert seen[0]['compiler']['flags'][:2] == ['-O2', '-mips2']
    assert all(p == profile for _, p in units)
    bodies = [u for u, _ in units]
    assert any('static int func_80001000(int x) { return x + g; }' in u for u in bodies)   # the static one as it is
    assert any('int func_80001000(int x) { return x - 1; }' in u and 'static int func_80001000' not in u for u in bodies)
    assert any('static int func_80001000(int x) { return x - 1; }' in u for u in bodies)  # an exported one as a static
    assert all('alpha' not in u.replace('int alpha(int x);', '') or 'alpha(int x);' in u for u in bodies)


def test_the_unit_takes_its_data_names_from_the_pairs_the_game_reads_in_the_same_place(monkeypatch):
    from decompnet import elfobj
    names = {0x80010000: ('D_80010000', 0), 0x80020004: ('gHandle', 4)}
    net = SimpleNamespace(_rom_target=lambda row: SimpleNamespace(relocs=[(0, 5, 0x80010000), (4, 6, 0x80010000), (8, 6, 0x80020004)]),
                          symbols=lambda pid: SimpleNamespace(name_at=lambda address: names.get(address, ('?', 9))))
    body = SimpleNamespace(relocs=[elfobj.Reloc(0, 5, '__osPiDevMgr', 0), elfobj.Reloc(4, 6, '__osPiDevMgr', 0),
                                   elfobj.Reloc(8, 6, '.bss', 4), elfobj.Reloc(12, 6, 'unseen', 0)])
    monkeypatch.setattr(elfobj, 'extract_function', lambda obj, name: body)
    assert library_units._data_names(net, {'id': 1}, {}, b'o', 'f', {}) == {'__osPiDevMgr': 'D_80010000'}


ONCE = '''static int convert(int x);
int print(int x) { return convert(x) + 1; }
static int convert(int x) { return x * 3; }
'''


def _calling(name, *addresses):
    words = b''.join((0x0C000000 | (a >> 2 & 0x3FFFFFF)).to_bytes(4, 'big') for a in addresses)
    return {**caller(name), 'target': words}


def test_a_large_static_the_game_jals_once_is_built_with_its_caller(library, monkeypatch):
    """Called once, IDO still doesn't inline a large helper: the target's `jal` says so."""
    monkeypatch.setattr(library_units, '_preprocessed', lambda *a: ONCE)
    library(_calling('print', FN['vram']))
    (unit,) = library_units.evidence(None, PROJ, FN)
    assert 'static int func_80001000(int x)' in unit and 'int print(int x)' in unit
    library(_calling('print', FN['vram'] + 4))
    assert library_units.evidence(None, PROJ, FN) == []


def test_a_caller_the_signature_table_named_finds_its_file(library, monkeypatch, tmp_path):
    from decompnet.port import ultralib
    monkeypatch.setattr(ultralib, 'root', lambda: tmp_path)
    monkeypatch.setattr(ultralib, 'source', lambda name, hint: (tmp_path / 'src/libc/x.c', '2.0I/libultra')
                        if name == 'print' and hint['fingerprint'] == 'abc' else None)
    asked = []
    monkeypatch.setattr(library_units, '_preprocessed', lambda folder, path, build: asked.append((path, build)) or ONCE)
    row = _calling('func_80002000', FN['vram'])  # the project never renamed it
    row['meta'] = json.dumps({'verified_assembly': {'verification_method': 'sdk-signature', 'name': 'print',
                                                    'corpora': ['c'], 'signature': 'abc'}})
    library(row)
    (unit,) = library_units.evidence(None, PROJ, FN)
    assert asked == [('src/libc/x.c', '2.0I/libultra')] and 'int func_80002000(int x)' in unit


def test_a_callers_own_file_is_tried_beyond_the_neighbours_size_limit(monkeypatch):
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: True)
    monkeypatch.setattr(library_units, 'available', lambda: True)
    monkeypatch.setattr(library_units, 'evidence', lambda net, proj, fn: ['int c(void){}'])
    monkeypatch.setattr(library_units, 'saved_units', lambda *a: [])
    monkeypatch.setattr(library_units, 'neighbour_trials', lambda *a: pytest.fail('guesses stay small'))
    from decomprepair import registry
    monkeypatch.setattr(registry, 'run', lambda *a, **kw: [('r', 'unit')])
    fn = {**FN, 'n_insns': 412}
    assert library_units.trials(None, PROJ, fn, '', '', OWN)[0][0] == 'unit'
    monkeypatch.setattr(library_units, 'evidence', lambda *a: [])
    assert library_units.trials(None, PROJ, fn, '', '', OWN) == []


def test_a_static_entrys_exported_caller_is_kept_in_the_guessed_unit():
    assert library_units._exported_callers(ONCE, 'convert') == {'print'}
    assert library_units._exported_callers(ONCE, 'print') == set()


SAVED = '''static int func_80001000(int x);
int alPull(int x) { return func_80001000(x) + func_80001000(x + 1); }
int func_80001000(int x) { func_80099990(x); return x * 3; }
'''


def test_a_matched_callers_saved_unit_is_judged_first_under_its_own_profile(library, monkeypatch):
    """Its C holds the open helper already: nothing has to be built, and no agent asked."""
    monkeypatch.setattr(library_units, 'neighbour_trials', lambda *a: pytest.fail('guesses come last'))
    monkeypatch.setattr(library_units, 'evidence', lambda *a: [])
    profile = {'toolchain': 'ido-5.3', 'flags': ['-O3', '-mips2', '-Wab,-r4300_mul']}
    cfg = {'compiler': {'toolchain': 'ido-7.1', 'flags': ['-O2']},
           'function_compilers': {'x': {**profile, 'function': 'alPull', 'vram': 0x80002000}}}
    net = SimpleNamespace(cfg=lambda proj: cfg)
    pull = {**caller('alPull', 'matched', SAVED), 'vram': 0x80002000}
    library(pull, {**caller('open', 'open', SAVED), 'vram': 0x80003000},
            {**caller('single', 'matched', 'int single(int x) { return func_80001000(x); }'), 'vram': 0x80004000},
            {**caller('exports', 'matched', 'int a(int x) { return x; }\nint exports(int x) { return func_80001000(x); }'),
             'vram': 0x80005000})
    assert library_units.trials(net, PROJ, FN, 'C', '', OWN) == [(SAVED, profile)]   # static by its prototype alone
    monkeypatch.setattr(library_units, 'profiles', lambda own: [])                  # its profile needs no IDO -O3 of ours
    assert library_units.trials(net, PROJ, FN, 'C', '', OWN) == [(SAVED, profile)]
    monkeypatch.setattr(library_units, '_ready', lambda toolchain: False)
    assert library_units.saved_units(net, PROJ, FN) == []


def test_a_name_left_by_the_game_a_unit_was_reused_from_takes_this_games(monkeypatch):
    from decompnet import elfobj

    def jal(address):
        return (0x0C000000 | address >> 2 & 0x3FFFFFF).to_bytes(4, 'big')

    row = {'name': 'alPull', 'vram': 0x80002000}
    target = jal(0x80059078) + jal(0x80001000) + jal(0x80003000) + bytes(4)
    names = {0x80059078: 'func_80059078', 0x80001000: 'func_80001000', 0x80003000: 'alFree'}
    table = SimpleNamespace(resolve=lambda name: {'func_800765F8': 0x800765F8, 'alFree': 0x80003000}.get(name),
                            name_at=lambda address: (names[address], 0) if address in names else ('func_80002000', 8))
    net = SimpleNamespace(symbols=lambda pid: table, _rom_target=lambda r: SimpleNamespace(code=target))
    relocs = [elfobj.Reloc(0, 4, 'func_800765F8', 0), elfobj.Reloc(4, 4, '.text', 0), elfobj.Reloc(8, 4, 'alFree', 0)]
    body = SimpleNamespace(code=bytes(16), relocs=relocs, big_endian=True)
    monkeypatch.setattr(elfobj, 'extract_function', lambda obj, name: body)
    ask = lambda: library_units._callee_names(net, {'id': 1}, row, b'o', 'alPull', {'alPull': (1, 0, 16)})  # noqa: E731
    assert ask() == {'func_800765F8': 'func_80059078'}
    body.code = bytes(12)            # another size: its calls stand elsewhere
    assert ask() == {}
    body.code, target = bytes(16), bytes(16)   # no `jal` in the game's copy there
    assert ask() == {}
    target = jal(0x80002008) + jal(0x80001000) + jal(0x80003000) + bytes(4)   # inside a function: no name to take
    assert ask() == {}
    # a function the unit only calls is no static of it, whatever stands at offset 0
    assert ('func_800765F8', 0x80059078) not in library_units._jal_targets(net, row, b'o', {'helper': (1, 0, 8)}, 'alPull')
    assert all(symbol == 'helper' for symbol, _ in library_units._jal_targets(net, row, b'o', {'helper': (1, 0, 8)}, 'alPull'))
