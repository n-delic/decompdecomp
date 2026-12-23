---
title: A slot-table tick drafted with two word cursors (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
an N64 racing game's sound slot tick (149 instructions): a countdown loop over 0x48-byte records, two float ramps
converted to u32 volumes. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g (the project default without -g leaves
nops and order rows). The m2c draft walked a second `s32 *` cursor at `&S + 0x24` (bytes written as word steps).

The source change, and the measured result before and after (scores, the judge used):
a typed record array with `i = 10; do { ..; slot++; } while (i-- != 0);` is exact at the first compile (saved best
2410 -> 0, app judge). From the draft: the existing goto_backward_loop and float_unsigned_conversion children, then
decomp-repair's m2c_bitwise_float_word_temp, word_cursor_byte_offset_from_first and shared_step_label_to_else_arms,
lockstep_pointer_fold and deref_member_store reach 0 (prove_chain). The last rows: a `*p = 0` store beside a global
decrement needs a member store to be scheduled as the target.

Failed experiments that would otherwise be repeated:
a `for (i = 10; i >= 0; i--, slot++)` loop (1365, bgez); `for (i = 0; i < 11; ..)` (1605, counts up).

What is controlled evidence and what is one function:
one function.
