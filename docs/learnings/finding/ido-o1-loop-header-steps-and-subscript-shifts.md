---
title: IDO -O1 register rows that name the loop header's steps, a walk's step or a subscript's own multiplication
kind: finding
compiler: ido-7.1 and ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-21
families: for_header_steps_to_body, word_triple_stride_index, guarded_record_walk_for, loop_weight_scope, base_offset_member_index, byval_struct_call_arg
---

## What the function looked like and the exact compiler and flags

Seven functions of an N64 racing game (60 to 83 instructions, `-g3 -O1 -mips1`), each with the right instructions and only
temporaries exchanged once m2c's draft was cleaned up (5 to 210). Every one is a loop or an address written another way.

## The source change, and the measured result before and after

| the rows | the source | score |
|---|---|---|
| the loop's tail loads its three stepped values in the reverse order | `for (i = 0; i < n; i++) { ..; p++; q++; }`, not `i++, p++, q++` in the header | 61 -> 0 |
| `sll $t8,$t7,2; subu $t8,$t8,$t7; sll $t9,$t8,2`: the last shift has a register of its own | `((f32 *) p)[i * 3 + 1]`, a flat array | 210 -> 0 |
| the same three instructions all in `$t8` | an array of 12-byte records, `p[i].y` (here 190, wrong) | |
| `addu $t2,$a0,$t4` (base first) in the test of a walk over records | `for (i = 0; p[i].first != 0; i++)`; the step inside the test, `p + (++i * K)`, puts the product first | 5 -> 0 |
| a parameter stored to its home and read back in the walk's body, then a second test of two conditions | `if (flag) while (p->next != NULL && p->dist < d) { p = p->next; n++; }`, not a `goto` over nested `if`s | 135 -> 0 |
| the base and `index * 4` in each other's temporaries, a constant offset on the load | `((s32 *) (p + 0x10))[i]`, the member array's element | 10 -> 0 |
| `lw $at; sw $at; lw $t5; sw $t5; lw $at; sw $at` into a call's stack arguments | the 12-byte record itself by value (exact under ido-5.3 only; ido-7.1 gives 150) | 185 -> 0 |

`while (p[i].first != 0) { ..; i++; }` with a halfword counter reads the counter back from the stack before the test
(490); the `for` keeps the sum in its temporary.

## What to try next time (and what did not work)

- Swapping the steps inside the header (`q++, p++, i++`) stops at 45: both header orders tried were worked in reverse.
- The first three rows are rules now; `prove_chain --families all` found no child for them before. The last three were found
  by the library already (`loop_weight_scope`, `base_offset_member_index`, `byval_struct_call_arg`).
- That the shift's register follows from two separate multiplications (the `* 3` in the source and the element size) is a
  hypothesis; it was read from the instructions, not from the compiler.
