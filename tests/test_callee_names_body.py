"""Which callees' matched C the repair families get: the body's calls, not the file's prototypes or m2c's macros."""
from decompnet import candidate_scope


def test_callee_names_come_from_the_body_without_macros_or_the_16_name_cap():
    prototypes = ''.join(f's32 aHelper{i:02}(s32);\n' for i in range(40))
    calls = ''.join(f'    aHelper{i:02}(1);\n' for i in range(30))
    source = (prototypes + 's32 nextRandom();\ns32 playSoundEffect();\n'
              'void func_8004FF70(void *arg0) {\n' + calls +
              '    M2C_FIELD(arg0, s32 *, 0) = nextRandom();\n    if (arg0) {\n        playSoundEffect(4);\n    }\n'
              '    func_8004FF70(arg0);\n}\n')
    names = candidate_scope._callee_names({'name': 'func_8004FF70'}, source)
    assert 'nextRandom' in names and 'playSoundEffect' in names
    assert 'M2C_FIELD' not in names and 'if' not in names and 'func_8004FF70' not in names
    assert 'aHelper35' not in names
    assert len(names) == 32


def test_callee_names_fall_back_to_the_whole_text_without_the_definition():
    names = candidate_scope._callee_names({'name': 'absent'}, 'void other(void) { helper(); }\n')
    assert names == ['helper', 'other']
