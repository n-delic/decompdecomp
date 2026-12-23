---
title: A switch arm's subscript written with the switch variable, not the case label, keeps per-case givs (KMC GCC 2.7.2 -O2)
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 446-instruction object spawner in an N64 racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. An outer
`for (i ...)` loop over two players holds an inner `for (j = 0; j < 4; j++)` with `switch (j) { case 0: ... case 3: }`,
and each arm stores into a two-dimensional record table `A[i][?].pos` (row 0x110 bytes, record 0x44) from a float
table of start positions. The target keeps four per-case values `i*0x110 + K*0x44` (case 0 uses `i*0x110`; the others
are 0x44/0x88/0xCC above it), spilled and each stepped by 0x110 per outer iteration.

The source change, and the measured result before and after (scores, the judge used):

- Writing each arm's subscript with the case label (`A[i][0]` in `case 0:`, `A[i][1]` in `case 1:` ...): 8596.
  GCC folds `K*0x44` into the symbol (`%lo(A+0x88)`), so only one `i*0x110` giv remains.
- The same arms written with the switch variable (`A[i][j]` everywhere): 5230, the only edit (fast_judge, which
  matched the app's score). CSE records the switch's jump equivalence `j == K` inside `case K:` and folds `j*0x44` to the
  constant, so each arm's address is the integer `i*0x110 + K*0x44`, which loop.c strength-reduces as a giv of the
  outer loop: the target's four spilled per-case values.
- The rest of the match (0): each arm's stores in the target's order (x then z in cases 0 and 2, z then x in 1 and 3:
  4801), the start-position table declared `extern const` so the scheduler moves both of an arm's loads above its first
  store (RTX_UNCHANGING_P: 2323; decomp-repair's `const_extern_read_table` now proposes it for `lwc1`/`ldc1` tables),
  and the callee's prototype returning `s32` (its own matched C does) while the result stays in an `s16` local: the
  truncation insns keep the inner loop large enough that loop.c does not hoist a `i*12` chain the target derives in the
  outer pass.

Rule: when a target keeps per-case pointer values that step with an outer loop inside a `switch (v)` arm, write the
arm's subscripts with `v`, not with the label, even though they are equal there.

Failed experiments that would otherwise be repeated:

- A flat one-dimensional index (`A[i*4 + K]`): 10917. A cast pointer index: 12878 (folded into the symbol again).
  `A[0][i*4 + K]`: 5470 but with unscaled givs. A pointer local set per case: 11377. Locals for x and z per arm: 5194.

What is controlled evidence and what is one function:

The 8596 -> 5230 step is controlled (one edit, all else equal). The CSE jump-equivalence explanation is read from the
RTL dumps (`-dsl`) of this one function; other switch shapes (a jump table versus a compare tree) were not tested.
The repair is on the machine's repair list (an extension of `arm_index_offsets`, which today only rewrites m2c byte
offsets).
