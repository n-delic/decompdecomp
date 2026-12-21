---
title: Two bit tests of one word stay apart when the word is a member array element
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2
evidence: verified
date: 2026-12-21
---

A 97-instruction N64 options-menu function (`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`, saved as a machine draft at 1155): it tests
two buttons of the active slot, then either loads a float from a byte table or stores it back, and formats two labels. Its matched neighbour has
the same two label calls. The target loads the slot's word once and tests it twice: `lw $v1, 0x28($v0)`, `andi $v0, $v1, 0x200`, `bnez`,
`andi $v0, $v1, 0x100`, `beqz`.

Written as `(slot[10] & 0x200) || (slot[10] & 0x100)` on a pointer local, GCC folds the pair to one `& 0x300`. The same test on an array inside a
global record, indexed by the slot, is not folded, and cse still shares the load:

```c
typedef struct { char pad[0x28]; s32 pressed[4]; } SlotTable;
if (((T.pressed[gSlot] & 0x200) || (T.pressed[gSlot] & 0x100)) && gBusy == 0) {
```

m2c keeps the tests apart with an assignment in the condition (`(t = *p) & 0x200 || t & 0x100`), which gives the same code. Hypothesis, not traced:
fold-const.c merges two bit tests only when the reference has no variable offset.

Measured with `fast_judge.py` in the otherwise exact source, one change each; the app then recorded the match:

| source | score |
| --- | --- |
| member array, `1.0f` written at both sites, the float a member of its record | 0 |
| the slot's word through a pointer local, `slot[10]` | 1590 |
| `& 0x300` written out | 1355 |
| `one = 1.0f;` in a local before the calls (exact in the neighbour) | 500 |
| the float read as a scalar global of its own, not as the record's member | 865 |

From the machine draft, the edits that mattered:

| edits so far | score |
| --- | --- |
| draft | 1155 |
| the table read `*(f32 *)(i + T)` typed `*(s8 *)(i + T)` (the target: `lb`, `mtc1`, `cvt.s.w`) | 885 |
| the scalar global written as `rec.m4`, the record declared (the target reads `4($s1)` off its held base) | 235 |
| the pool float `(t = D_POOL)` and `t` written `1.0f` twice | 20 |
| the label table's base set before the index is scaled | 0 |

The member counts as a plain member only: `*(f32 *)&rec.m4` at every site is still 1155. Under the 0004 build the exact source is 1650.

Repairs: decomp-repair rule `converted_table_read_type` makes the first step and `allocation_lever` the last; extensions of
`asm_member_view` and `float_literal_global` for the two between are on the repair list.
