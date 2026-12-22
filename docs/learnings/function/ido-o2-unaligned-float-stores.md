---
title: mfc1 then swl/swr is a float stored through an __unaligned pointer (IDO 5.3 -O2)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
family: unaligned_float_store
---

A 52-instruction N64 vertex setter: it walks three pointers to a 20-byte element and stores four floats in it, the
last as 1.0 when its source is zero and `1.0 - x` when not. The function's profile was `-O1 -mips1` (saved best 4520);
the target has `bc1fl` and filled delay slots, which is `-O2 -mips2`.

Each store is `lwc1 $f4, 0($a3); mfc1 $t3, $f4; swl $t3, 4($v0); swr $t3, 7($v0)`: a float value stored where only byte
alignment is known. m2c writes it as `M2C_UNALIGNED32(x)`, a macro it never defines.

The source changes, and the measured results (fast_judge, all under the `-O2 -mips2` profile above):

| source | score |
| :-- | --: |
| m2c draft | 6660 |
| draft with `*(__unaligned f32 *) (p + K) = x;` for the five stores, `1.0f` for `0x3F800000` | 1480 |
| and `1.0` for m2c's `unset_f5` | 5 |
| and the local `t = (f64) x` written at the compare and at the subtraction | 0 |

- `unset_f5` is the upper half of a double: the target sets it with `mtc1 $at` in the slot of `bc1fl`, and m2c loses it
  across the branch.
- The last 5 was `c.eq.d $f0, $f16` against the target's `c.eq.d $f16, $f0`.
- From the saved best (3550 under this profile) the unaligned stores alone give 1480; the library then reaches 0 by
  itself (`store_run_move` 125, `reload_temp_inline` 105, `split_read_modify_write` 0): its first store was written
  before the pointer it goes through was complete.

Failed experiments that would otherwise be repeated:

- A copy of a four-char struct for each store (3415): it moves the word with `lwl`/`lwr`, so there is no `mfc1`.
- `__unaligned` on a record's member (`__unaligned f32 unk4;`) compiles and changes nothing: the stores stay `swc1`.
  It must be on what the pointer points to, in the cast or in a typedef.
- `0.0 == t` for `t == 0.0` changes nothing (5).
- `#pragma pack(1)`, likely what the game had, is refused by the app, so it was not measured.

What is controlled evidence and what is one function: each row of the table is one edit on the row above, all on one
function.

The permuter: decomp-repair #4286 adds the rules `unaligned_float_store`, `unset_double_one_branch_slot` and
`cached_double_compare_inline`, which take the m2c draft 6660 -> 1480 -> 5 -> 0 in that order.
