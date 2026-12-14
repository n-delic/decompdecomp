---
title: A row-fill loop's stored symbol and literal held in locals set before it (SN 2.8.1, -fno-strength-reduce)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -fno-strength-reduce
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 503-instruction N64 text-menu builder (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
-fno-strength-reduce`, a per-function profile; the game's saved profile lacked `-fno-strength-reduce`). Its opening loop
fills sixteen 16-byte row records: `sw` of a cursor, of a string table's address and of the constant 6. The target sets
`lui; addiu $t0, %lo(table)` and `addiu $a3, $zero, 6` in the preheader and stores `$t0`/`$a3` in the body; `$a3` is
still 6 at the first `sprintfToBuffer` after the loop.

The source change, and the measured result before and after (scores, the judge used):

All with fast_judge under the profile above, from the saved best (470, a backward-goto loop with the values as literals
and one store in a `do { } while (0)` fence):
- goto loop as `do { } while (i < 0x10);` (`goto_backward_loop`): 120 (literals are rebuilt in the body).
- plus the stored values in locals (`source = D_table; kind = 6;`), fence kept: 60.
- plus the fence opened: 0. Where the locals are set matters: right before the `do` 120, after the counter's `i = 0;`
  (among the entry assignments) 0.
- Under the game's default profile (no `-fno-strength-reduce`) the exact C scores 530.
decomp-repair `loop_store_operand_locals` offers the whole combination, one child per place in the run of assignments
before the loop. The exact pair had in fact been kept by an earlier `try_compiler` at score 0 and never suggested; the
drafts-under-other-profiles pass now applies such a kept exact attempt (decompdecomp #6615).

Failed experiments that would otherwise be repeated:

`prove_chain --families all` under the profile stalls at 120 after `goto_backward_loop`; `goto_loop_invariants`,
`loop_fence_unwrap` and `store_constant_web` give no child that moves it. An extra `kind` argument to the variadic
`sprintfToBuffer` (from an older attempt) is not needed.

What is controlled evidence and what is one function:

One function; the placement and fence effects were each measured once from the same seed.
