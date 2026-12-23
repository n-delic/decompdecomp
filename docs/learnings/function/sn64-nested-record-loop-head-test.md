---
title: SN64 nested record loop, subscripts and a test at the head of the outer loop
kind: function
compiler: SN64 2.81 -G0 -mips3 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 144-instruction N64 save-stream
serialiser, SN64 2.81 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. Its end is a 4 by 2 loop over a
record's `u8 [4][2]` and `u16 [4][2]` members, with `slti`/`beqz` at the outer loop's head, a `j` back to it and two
strength-reduced offsets (`addiu $s3, $s3, 2`, `addiu $s4, $s4, 4`).

The source change, and the measured result before and after (scores, the judge used): m2c's stepped offsets and pointer
(saved best 25, five register rows) written as two-dimensional member subscripts, with the outer loop
`while (1) { if (i >= 4) break; for (j = 0; j < 2; j++) { .. } i++; }` and `&global` passed directly: 0 (app judge).

Failed experiments that would otherwise be repeated: a plain `for (i = 0; i < 4; i++)` is 475 (GCC rotates it into a
guarded do-while). The subscripts with m2c's `for (;;) { j = 0; if (i < 4) { ..; continue; } break; }` are 35; with a
pointer local for the global as well, 95. The head-test loop with the stepped offsets kept is 490.

What is controlled evidence and what is one function: one function. The loop form is decomp-repair rule
`endless_if_continue_break_head_test`; the offsets to subscripts rewrite is a queued repair.
