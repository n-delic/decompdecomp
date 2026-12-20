"""The matched-predecessor lane: a dead epilogue after an infinite loop is placed by its real predecessors' C."""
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


def test_dead_epilogue_needs_the_unconditional_branch_before_it():
    assert pu.dead_epilogue(LOOP_ASM)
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


def test_unit_refuses_one_symbol_with_two_types():
    other = 'extern char D_1[];\nvoid entry(void) { g(D_1); while (1); }\n'
    assert pu.unit([A, other], 'entry') is None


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


def test_variants_offer_one_unit_per_predecessor_count_only_for_a_dead_epilogue():
    proj = {'id': 1, 'arch': 'mips'}
    rows = [_row('first', 0x80001000, 0x80, source=A), _row('second', 0x80001080, 0x80, source=B)]
    fn = {'name': 'entry', 'vram': 0x80001100}
    out = pu.variants(_Net(rows), proj, fn, C, LOOP_ASM)
    assert [family for family, _ in out] == [pu.FAMILY, pu.FAMILY]
    assert out[0][1].index('s32 second(s32 arg0)') < out[0][1].index('void entry(void)')
    assert 'void first(u8 *arg0)' in out[1][1] and 'void first' not in out[0][1]
    assert pu.variants(_Net(rows), proj, fn, C, PLAIN_ASM) == []
