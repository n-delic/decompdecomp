---
title: IDO -O1, a do/while that tests a copy of the stepped s16 counter is the for loop, and indices are read afresh per statement
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- An 81-instruction N64 function that copies seven fields and then shifts seven history arrays down by one element, thirteen
  times. Saved best 310 (250 with `-g3 -O2 -mips1`, every row a register): one `s32` local per statement for the index and a
  `volatile s16` counter, fitted to `-O2`. At the right profile that C scores 3739.
- The tells of `-O1`: the counter is loaded from its frame home in every statement, and every value sits in a fresh
  temporary (`$t8`, `$t9`, `$t0`, ...). `nop` after those loads says `-mips1`; `addiu $sp` first in the prologue says `-g3`.

The source change:

- `i = 0; do { ..; t = i + 1; i = t; } while (t < 13);` is `for (i = 0; i < 13; i++) { .. }`, the copy `t` gone.
- The arrays indexed by the counter (`p->a[i] = p->a[i + 1];`), no index local. IDO shares the scaled index inside one
  statement and adds the base twice, once for the load and once for the store, as the target does.

Measured result (score before -> after, and which judge):

- App: 310 -> 0 (an exact `compiler_experiments` trial, applied to this function only) with typed arrays and the `for`.
- Isolated judge, from the m2c draft under the right profile: 926, `product_local_inline` 245,
  `base_offset_record_address` 210, then the `for` 0. The `for` alone on the draft: 712.
- `addiu $t9, $t7, 1; sll $t0, $t9, 16; sra $t2, $t0, 16; slti $at, $t2, 13; bnez $at; sh $t9` is the `for`'s step and test.
  With `i++; } while (i < 13);` the counter is read back from its home instead (565 on the typed source).
- Without `-g3` the same source is 60: `addiu $sp` moves down past the first loads.

What did not work, so nobody repeats it:

- `register` on the copy: 30, six register rows. None of the 1,041 other library children judged there improved it.
- A chain from the saved best: 3739 -> 3453 in 400 judged variants. Start from the draft when the best was fitted to another
  profile.

The library: decomp-repair rule `stepped_copy_do_while_for` (RetroReversing/decomp-repair#3861). It asks for a counter
started at 0, a positive literal bound, no `continue` in the body and no other read of the copy.

Two more of the same game, matched the same way (saved C fitted to a profile without `-g3`), with families the library has:

- A 193-instruction setter of three tables: 115 -> 0 with an unread `f32` second parameter dropped (`unused_parameter_drop`)
  and `-g3`. Each alone is no better: without `-g3` dropping it gives 160, and `-g3` with it stays at 115.
- An 89-instruction menu drawer: 320 -> 200 with `-g3 -O1 -mips1`, then 0 with a local that staged a global for the first
  test written as the global (`reload_temp_inline`). Without `-g3` the same edit is 420.
