---
title: KMC GCC 2.7.2 schedules a global's load above the prologue (the entry is found too late), and `(*T)->m` is not `T[0]->m`
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 90-instruction N64 timer routine (a negative float global means idle; once a random draw passes 0.95 it stores the
game time and clears a halfword in each of 24 records through a pointer table; later it restores them and sets a
float), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, reached only through a pointer.

Its extent began at the `addiu $sp,$sp,-0x18`, so its first block was `nop; bc1f` on an FP condition nothing set, and
a later block read `$f2` and `$f4` nothing set (m2c: `s32 unset_condition_bit; f32 unset_f2, unset_f4;`). The five
words before it, left at the end of the previous extent (otherwise float constants), were
`lui $at; lwc1 $f2, %lo(G)($at); mtc1 $zero, $f4; nop; c.lt.s $f2, $f4`: the scheduler moved the test's load, its zero
and the compare above the prologue. A function whose first block branches on an FP condition it never sets, or reads a
float register outside `$f12`/`$f14`, starts earlier.

The source change, and the measured result before and after (scores, the judge used):

- `propose_change extend_start entry=<the lui>` (agent boundary call; the claim has to be released first, with one
  compile), then the C written from the target: exact at the first compile (2991 for m2c's draft of the late extent ->
  0, the app's judge).
- From m2c's draft of the corrected extent (3492, the app's judge through fast_judge), the path the library needs, each
  early step worse alone: raw addresses as externs, the pointer table included (4401; `absolute_address_symbol` makes
  the scalars only, repair request 1797971458-a06d); the loop counter's `= 0` moved from before the call into the arm
  (`guard_entry_init_sink`, 3760); the table's element as a record with an `s16` member instead of `M2C_FIELD(.., u16 *,
  4)` (3500: GCC 2.7.2 lets a store to a struct member pass a scalar global's load, so the loop-invariant global read is
  hoisted out of the second loop; `-1` stored to `s16` is `addiu -1`, to `u16` `ori 0xffff`); and
  `D_8014B7B0[0]->unk4` for `(*D_8014B7B0)->unk4` (0). The last is the same C, but the dereference of an array name is
  expanded as the array's address, which cse shares with the later `lui`/`addiu` of the same table for the loop cursor,
  so one `lui` goes missing and the registers after it move; `T[0]` is loaded from its own `lui`/`lw %lo(T)`. decomp-repair
  rule `deref_global_first_subscript` (#4630).

Failed experiments that would otherwise be repeated:

- Sizing the table (`[24]` against `[]`), one counter for both loops, the comparison flags as m2c's `v = 1; if (!(c))
  v = 0;` against `(a > K) | (b < 0.0f)`, and an index `for` against m2c's cursor `do`/`while`: no change at 3500.
- prove_chain from the corrected draft, all families, no cap: 3492 -> 3280 by other spellings and stalls there.

What is controlled evidence and what is one function:

One function. The `(*T)->m` / `T[0]->m` difference is controlled (one edit, everything else equal, 3500 -> 0); the
in-struct store versus scalar global load hoist is one edit as well (3760 -> 3500) but not checked against the
compiler's alias code.
