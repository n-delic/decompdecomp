"""The matched-predecessor lane: a dead epilogue after an infinite loop is placed by its real predecessors' C."""
from decompnet.app import predecessor_context
from decompnet.app import predecessor_units as pu

LOOP_ASM = """glabel func_80083910
  addiu $sp, $sp, -0x18
  sw $ra, 0x14($sp)
.L1:
  jal func_80001000
   nop
  b .L1
   nop
  lw $ra, 0x14($sp)
  addiu $sp, $sp, 0x18
  jr $ra
   nop
"""

PLAIN_ASM = """glabel f
  addiu $sp, $sp, -0x18
  sw $ra, 0x14($sp)
  jal func_80001000
   nop
  lw $ra, 0x14($sp)
  addiu $sp, $sp, 0x18
  jr $ra
   nop
"""


PADDED_ASM = LOOP_ASM.replace('  b .L1\n   nop\n', '  b .L1\n   nop\n  nop\n  nop\n')
FILLED_ASM = LOOP_ASM.replace('  jal func_80001000\n   nop\n  b .L1\n   nop\n', '  jal func_80001000\n   nop\n  b .L1\n   addiu $a0, $a0, 1\n  nop\n')


def test_dead_epilogue_needs_the_unconditional_branch_before_it():
    assert pu.dead_epilogue(LOOP_ASM)
    # A target that keeps padding nops before its restores (a thread entry at 28 mod 32 has one), or a filled slot.
    assert pu.dead_epilogue(PADDED_ASM) and pu.dead_epilogue(FILLED_ASM)
    assert not pu.dead_epilogue(PLAIN_ASM)
    assert not pu.dead_epilogue('')


A = """#ifndef M2C_DEFINES
#define M2C_DEFINES
typedef s32 M2C_UNK;
#endif
M2C_UNK print(M2C_UNK *, void *);
s32 strlen(void *);
extern M2C_UNK D_1;
typedef struct { s32 a; } Rec;

void first(u8 *arg0) {
    if (strlen(arg0) >= 4) { print(&D_1, arg0); }
}
"""

B = """extern s32 strlen(s32);
extern s32 first(u8, s32);
typedef struct { s32 a; } Rec;

s32 second(s32 arg0) {
    first((u8 *) arg0);
    return strlen(arg0);
}
"""

C = """typedef struct { u16 b; } Rec;
void print();
s32 second();

void entry(void) {
    Rec r;
    print("x", &r);
    while (1) { second(0); }
}
"""


def test_unit_reconciles_prototypes_and_typedefs():
    text = pu.unit([A, B, C], 'entry')
    assert text is not None
    # strlen: two prototypes that disagree, written once without one.
    assert text.count('strlen();') == 1 and 's32 strlen(void *)' not in text and 'strlen(s32)' not in text
    # print: m2c's prototype and the entry's `void print();` disagree too: one unprototyped declaration.
    assert text.count('print();') == 1 and 'M2C_UNK print(M2C_UNK *' not in text
    # first and second are defined in the unit: the disagreeing prototypes after their definitions go.
    assert 'extern s32 first(u8, s32);' not in text and 's32 second();' not in text
    # An identical typedef is dropped; a different one is renamed in its own file.
    assert text.count('typedef struct { s32 a; } Rec;') == 1
    assert 'typedef struct { u16 b; } Rec_u2;' in text and 'Rec_u2 r;' in text
    # Line structure survives next to preprocessor lines.
    assert '#endif\n' in text


def test_unit_declares_a_symbol_with_two_types_once_and_casts_each_use():
    other = ('extern char D_1[];\nextern u16 *D_2;\n'
             'void entry(void) { g(D_1, &D_1); g(D_2, D_2[1]); D_2 = 0; while (1); }\n')
    first = 'extern s32 D_2;\nvoid head(void) { D_2 = 0; }\n'
    text = pu.unit([A, first, other], 'entry')
    assert text is not None
    # The scalar declarations win; never `*(T *)&D`, which IDO builds in a register.
    assert text.count('extern M2C_UNK D_1;') == 2 and 'char D_1[]' not in text
    assert text.count('extern s32 D_2;') == 2 and 'u16 *D_2' not in text and '*(' not in text.split('void entry')[1]
    body = text.split('void entry')[1]
    assert 'g(((char (*)) &D_1), ((char (*)[]) &D_1));' in body
    assert 'g(((u16 *) D_2), ((u16 *) D_2)[1]); D_2 = 0;' in body
    # The first file keeps its own spelling.
    assert 'print(&D_1, arg0)' in text


def test_unit_refuses_an_array_assigned_through_another_type():
    first = 'extern s32 D_3;\nvoid head(void) { D_3 = 0; }\n'
    other = 'extern char D_3[];\nvoid entry(void) { D_3 = 0; while (1); }\n'
    assert pu.unit([first, other], 'entry') is None


def test_unit_prefers_read_bearing_narrow_signedness_over_write_only():
    writer = 'extern s8 gState;\nvoid p1(void) { gState = 0x61; }\n'
    reader = 'extern u8 gState;\nvoid p2(void) { if (gState != 0x67) { gState = 0x67; } }\n'
    entry = 'void entry(void) { while (1); }\n'
    text = pu.unit([writer, reader, entry], 'entry')
    assert text is not None
    assert text.count('extern u8 gState;') == 2 and 'extern s8 gState;' not in text
    assert 'if (gState != 0x67)' in text and '((u8) gState)' not in text


def test_an_earlier_prototype_takes_the_later_definitions_header():
    first = 'void later(u32, char *, void *);\nvoid head(void) { later(1, 0, 0); }\n'
    second = 'void later(s32 a, s32 b, u8 *c) {\n}\nvoid entry(void) { while (1); }\n'
    text = pu.unit([first, second], 'entry')
    assert 'void later(s32 a, s32 b, u8 *c);' in text and 'u32, char *' not in text


def test_a_function_declared_as_data_takes_the_definitions_header():
    """An earlier file takes a later thread entry's address as `extern M2C_UNK entry;`: cfe refused the unit."""
    starter = 'extern M2C_UNK entry;\nvoid head(void) { start(&entry); }\n'
    text = pu.unit([starter, 'void entry(s32 arg0) { while (1); }\n'], 'entry')
    assert 'M2C_UNK' not in text and 'void entry(s32 arg0);\nvoid head' in text
    assert 'start(&entry);' in text


def test_a_function_declared_as_data_takes_another_files_prototype():
    starter = 'extern M2C_UNK other;\nvoid head(void) { start(&other); }\n'
    caller = 'void other(s32);\nvoid check(void) { other(1); }\n'
    text = pu.unit([starter, caller, 'void entry(void) { while (1); }\n'], 'entry')
    assert 'M2C_UNK' not in text and text.count('void other(s32);') == 2 and 'start(&other);' in text


def test_the_dead_epilogue_starts_after_a_delay_slot_that_reads_as_a_restore():
    assert pu.epilogue_at(LOOP_ASM) == 6
    assert pu.epilogue_at(LOOP_ASM.replace('  b .L1\n   nop\n', '  b .L1\n   lw $a0, 0($a1)\n')) == 6


def test_unit_needs_the_entry_definition():
    assert pu.unit([A, B], 'entry') is None


class _Store:
    def __init__(self, rows):
        self.rows = rows

    def all(self, query, project_id, below, above, limit):
        found = [r for r in self.rows if above <= r['vram'] < below]
        return sorted(found, key=lambda r: -r['vram'])[:limit]


class _Net:
    def __init__(self, rows):
        self.store = _Store(rows)

    def project_store(self, _):
        return self.store


def _row(name, vram, size, status='matched', source='void x(void) {}'):
    return {'name': name, 'vram': vram, 'size': size, 'status': status, 'matched_source': source}


def test_predecessors_stop_at_a_gap_or_an_unmatched_function():
    fn = {'name': 'entry', 'vram': 0x80001100, 'asm': LOOP_ASM}
    proj = {'id': 1, 'arch': 'mips'}
    rows = [_row('p0', 0x80000F00, 0x80), _row('p1', 0x80001000, 0x40, status='open'),
            _row('p2', 0x80001040, 0x40), _row('p3', 0x80001080, 0x80)]
    assert [r['name'] for r in pu.predecessors(_Net(rows), proj, fn)] == ['p2', 'p3']
    rows[1]['status'] = 'matched'
    assert [r['name'] for r in pu.predecessors(_Net(rows), proj, fn)] == ['p1', 'p2', 'p3']
    assert pu.predecessors(_Net(rows), dict(proj, arch='ppc'), fn) == []


def test_sources_drop_a_predecessor_a_later_unit_already_holds():
    rows = [{'matched_source': 'void a(void) {\n}\n'}, {'matched_source': 'void b(void) {\n}\n'},
            {'matched_source': 'void a(void) {\n}\nvoid b(void) {\n}\nvoid c(void) {\n}\n'},
            {'matched_source': 'void d(void) {\n}\n'}]
    assert pu._sources(rows) == [rows[2]['matched_source'], rows[3]['matched_source']]


def test_variants_offer_the_files_aligned_start_first_even_six_functions_back():
    """A thread entry at 28 mod 32: its three nearest predecessors start at 16 mod 32 and can't place the epilogue's
    nops; the matched function six back starts at 0 mod 32, where its file did."""
    proj = {'id': 1, 'arch': 'mips'}
    sizes = [0x13C, 0x160, 0x114, 0xA80, 0x100, 0xEC]
    rows, vram = [], 0x80083560
    for i, size in enumerate(sizes):
        rows.append(_row(f'p{i}', vram, size, source=f'void p{i}(void) {{\n}}\n'))
        vram += size
    fn = {'name': 'entry', 'vram': vram}
    # The target's epilogue is 32-aligned from the object's start: nine instructions into an entry at 28 mod 32.
    asm = LOOP_ASM.replace('  b .L1\n   nop\n', '  b .L1\n   nop\n  nop\n  nop\n  nop\n')
    out = pu.variants(_Net(rows), proj, fn, 'void entry(void) { while (1); }\n', asm)
    assert vram % 32 == 28 and (vram + 4 * pu.epilogue_at(asm)) % 32 == 0 and len(out) == 4
    first = out[0][1]
    assert first.index('void p0(void)') < first.index('void p5(void)') < first.index('void entry(void)')
    assert 'void p0' not in out[1][1] and 'void p5' in out[1][1]


def test_variants_offer_one_unit_per_predecessor_count_only_for_a_dead_epilogue():
    proj = {'id': 1, 'arch': 'mips'}
    rows = [_row('first', 0x80001000, 0x80, source=A), _row('second', 0x80001080, 0x80, source=B)]
    fn = {'name': 'entry', 'vram': 0x80001100}
    out = pu.variants(_Net(rows), proj, fn, C, LOOP_ASM)
    assert [family for family, _ in out] == [pu.FAMILY, pu.FAMILY]
    assert out[0][1].index('s32 second(s32 arg0)') < out[0][1].index('void entry(void)')
    assert 'void first(u8 *arg0)' in out[1][1] and 'void first' not in out[0][1]
    assert pu.variants(_Net(rows), proj, fn, C, PLAIN_ASM) == []


def test_unit_drops_a_volatile_only_difference_instead_of_casting_the_value():
    """`((volatile s32) D)` casts a value, so it is no volatile access and the predecessor that declared it volatile
    came out short: its closing test becomes a guard return, which reads D again without the qualifier."""
    plain = 'extern s32 gD;\nvoid head(void) { gD = 1; }\n'
    second = ('extern volatile s32 gD;\nvoid check(void) {\n    gD = 2;\n'
              '    if (gD != 0) {\n        take(gD);\n        take(gD);\n    }\n}\n')
    entry = 'extern s32 gD;\nvoid entry(void) { while (1) { take(gD); } }\n'
    text = pu.unit([plain, second, entry], 'entry')
    assert 'volatile' not in text and '((s32) gD)' not in text
    assert text.count('extern s32 gD;') == 3
    assert 'if (gD == 0) { return; }\n    {\n        take(gD);\n        take(gD);\n    }\n}' in text


def test_unit_keeps_the_entry_s_volatile_accesses():
    plain = 'extern s32 gD;\nvoid head(void) { gD = 1; }\n'
    entry = 'extern volatile s32 gD;\nvoid entry(void) { gD = 0; while (1) { take(gD); } }\n'
    text = pu.unit([plain, entry], 'entry')
    body = text.split('void head(void) { gD = 1; }')[1]
    assert 'extern s32 gD;' in body and 'extern volatile' not in text
    assert '(*(volatile s32 *) &gD) = 0;' in body and 'take((*(volatile s32 *) &gD));' in body


def test_unit_reads_another_type_without_casting_to_a_volatile_value():
    first = 'extern s32 gD;\nvoid head(void) { gD = 1; }\n'
    second = 'extern volatile u16 gD;\nvoid check(void) { take(gD); }\n'
    text = pu.unit([first, second, 'void entry(void) { while (1); }\n'], 'entry')
    assert 'take(((u16) gD));' in text and 'volatile' not in text


def test_variants_reach_eight_predecessors_and_the_judge_takes_the_nine_functions():
    proj = {'id': 1, 'arch': 'mips'}
    rows, vram = [], 0x80001000
    for i in range(8):
        size = 0x40 if i == 0 else 0x50
        rows.append(_row(f'p{i}', vram, size, source=f'void p{i}(void) {{\n}}\n'))
        vram += size
    fn = {'name': 'entry', 'vram': vram}
    asm = LOOP_ASM.replace('  b .L1\n   nop\n', '  b .L1\n   nop\n' + '  nop\n' * 6)
    assert (fn['vram'] + 4 * pu.epilogue_at(asm)) % 32 == 0
    out = pu.variants(_Net(rows), proj, fn, 'void entry(void) { while (1); }\n', asm)
    assert any('void p0(void)' in text and 'void p7(void)' in text for _, text in out)
    assert predecessor_context.MAX_FUNCTIONS >= 9 and pu.MAX_PREDECESSORS == predecessor_context.MAX_FUNCTIONS - 1


CALL_ASM = """glabel update
  jal draw
   nop
  jr $ra
   nop
"""

RELOAD = [('>', '', 'sw $t6, %lo(D_80129580)($at)'), (' ', 'jal draw', 'jal draw'), (' ', 'nop', 'nop')]


def test_a_store_over_a_call_that_the_target_lacks_is_seen():
    assert pu.held_over_call(RELOAD)
    assert not pu.held_over_call([(' ', 'jal draw', 'jal draw'), ('|', 'sw $t6, %lo(D_1)($at)', 'sw $t7, %lo(D_1)($at)')])
    assert not pu.held_over_call([('>', '', 'sw $t6, %lo(D_1)($at)')])


def test_the_called_predecessor_stands_in_front_for_an_ido_o2_static(monkeypatch):
    from types import SimpleNamespace

    from decompnet import project
    rows = [{'name': 'draw', 'vram': 0x80001000, 'size': 16, 'status': 'matched', 'matched_source': 'void draw(void) {\n}\n'},
            {'name': 'other', 'vram': 0x80001010, 'size': 16, 'status': 'matched', 'matched_source': 'void other(void) {\n}\n'}]
    store = SimpleNamespace(all=lambda sql, *args: rows[::-1] if 'DESC' in sql else rows)
    net = SimpleNamespace(project_store=lambda pid: store, cfg=lambda proj: {})
    own = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips2']}
    monkeypatch.setattr(project, 'compiler_for', lambda *a: own)
    fn = {'name': 'update', 'vram': 0x80002000}
    source = 'void update(void) {\n    draw();\n}\n'
    proj = {'id': 1, 'arch': 'mips'}
    units = [text for _, text in pu.variants(net, proj, fn, source, CALL_ASM, RELOAD)]
    assert len(units) == 2 and 'void draw(void)' in units[0] and 'void other(void)' not in units[0]
    assert 'void other(void)' in units[1]
    assert pu.variants(net, proj, fn, source, CALL_ASM) == []
    own['flags'] = ['-O1']
    assert pu.variants(net, proj, fn, source, CALL_ASM, RELOAD) == []


MUL_ASM = 'glabel vec2Length\n  mul.s $f12, $f12, $f12\n  nop\n  mul.s $f14, $f14, $f14\n  add.s $f12, $f12, $f14\n  j sqrtf\n   nop\n'


def test_a_leading_float_multiply_takes_the_nearest_predecessor_even_open(monkeypatch):
    """A KMC vector length was one leading `nop` off alone (gas's VR4300 workaround before an object's first `mul.s`)
    and exact with its neighbour's saved C in front, though that neighbour was still open."""
    from types import SimpleNamespace

    from decompnet import project
    rows = [{'name': 'len3', 'vram': 0x800C880C, 'size': 0x50, 'status': 'open', 'matched_source': None,
             'best_source': 'f32 len3(f32 x, f32 y, f32 z) {\n    return x;\n}\n'}]
    store = SimpleNamespace(all=lambda sql, *args: rows)
    net = SimpleNamespace(project_store=lambda pid: store, cfg=lambda proj: {})
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}
    monkeypatch.setattr(project, 'compiler_for', lambda *a: own)
    fn = {'name': 'vec2Length', 'vram': 0x800C885C}
    source = 'f32 vec2Length(f32 x, f32 z) {\n    return sqrtf(x * x + z * z);\n}\n'
    proj = {'id': 1, 'arch': 'mips'}
    units = [text for _, text in pu.variants(net, proj, fn, source, MUL_ASM)]
    assert len(units) == 1 and units[0].index('f32 len3(') < units[0].index('f32 vec2Length(')
    # not after another first instruction, not under IDO, not across a gap
    assert pu.variants(net, proj, fn, source, MUL_ASM.replace('mul.s $f12, $f12, $f12\n  nop\n', 'lwc1 $f4, 0($a0)\n')) == []
    own['toolchain'] = 'ido-5.3'
    assert pu.variants(net, proj, fn, source, MUL_ASM) == []
    own['toolchain'] = 'gcc-2.7.2-kmc'
    rows[0]['size'] = 0x40
    assert pu.variants(net, proj, fn, source, MUL_ASM) == []


def test_a_unit_is_offered_under_the_profile_its_predecessors_were_matched_with(monkeypatch):
    """Two threads behind functions matched only under ido-5.3 could not be linked under the project's ido-7.1."""
    from decompnet import project
    rows = [_row('first', 0x80001000, 0x80, source=A), _row('second', 0x80001080, 0x80, source=B)]
    own = {'toolchain': 'ido-7.1', 'flags': ['-O2', '-woff', '649']}
    profiles = {'entry': own, 'first': {'toolchain': 'ido-5.3', 'flags': ['-O2']}, 'second': own}
    monkeypatch.setattr(project, 'compiler_for', lambda cfg, vram, row: profiles[row['name']])
    net = _Net(rows)
    net.cfg = lambda proj: {}
    fn, proj = {'name': 'entry', 'vram': 0x80001100}, {'id': 1, 'arch': 'mips'}
    (text, profile), = pu.profiled(net, proj, fn, C, LOOP_ASM)
    assert profile == {'toolchain': 'ido-5.3', 'flags': ['-O2']} and 'void first(u8 *arg0)' in text
    # the same compiler with its warnings silenced is the same profile
    profiles['second'] = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-woff', '649']}
    assert len(pu.profiled(net, proj, fn, C, LOOP_ASM)) == 2
    # two other profiles in one unit: neither is the file's
    profiles['second'] = {'toolchain': 'ido-5.3', 'flags': ['-O1']}
    assert [p['flags'] for _, p in pu.profiled(net, proj, fn, C, LOOP_ASM)] == [['-O1']]
    # nothing where every predecessor has the entry's own, or without the dead epilogue
    assert pu.profiled(net, proj, fn, C, PLAIN_ASM) == []
    profiles.update(first=own, second=own)
    assert pu.profiled(net, proj, fn, C, LOOP_ASM) == []
