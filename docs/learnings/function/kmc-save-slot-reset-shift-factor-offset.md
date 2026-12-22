---
title: A slot record's byte store kept off the copy's saved pointer by writing the slot offset as (i * 35) << 8 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 66-instruction N64 save-slot reset (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It clears a slot's 0x2300-byte
buffer with `memset(B + 0x10 + i * 0x2300, 0, 0x2300)`, copies an 8-byte packed record to `B + 0x11 + i * 0x2300`, then
stores `B[0x19 + i * 0x2300] = 1`. The target keeps `B + 0x10` in `$s0` across the call, builds the copy's destination
in `$s0` (`addiu $s0,$s0,1; addu $s0,$s1,$s0`), and then writes the byte store absolutely:

```
addiu $v0, $zero, 1
lui   $at, %hi(B + 0x19)
addu  $at, $at, $s1        # $s1 = i * 0x2300
sb    $v0, %lo(B + 0x19)($at)
```

The saved best (565) wrote every site as `i * 0x2300`, and cse reused the copy's pointer for the store
(`addiu $s0,$s0,9; addu $s0,$s1,$s0; sb $v0,0($s0)`), which also moved the record copy's registers
(`$a1`/`$v0`/`$v1` became `$a2`/`$v1`/`$a0`).

The source change, and the measured result before and after (scores, the judge used):

565 -> 0 (`fast_judge.py`, confirmed by `compile_and_diff`): the byte store alone written as
`B[0x19 + ((i * 35) << 8)] = 1;` (the same value; the other two sites keep `i * 0x2300`). The decomp-repair family
`const_mul_shift_factor` (module `kmc_expr_shape_repairs`, in v0.6.716) proposes it: `prove_chain.py --families all`
found it at step 1. It is routed to the draft, beam and local lanes, so this was not a missing repair. The function's
history showed only six local-repair trials on the 565 best, so nothing had run the family on it.

Hypothesis (not checked in the compiler source): the shift form expands to different RTL than the `mult` by 0x2300, so
the first cse does not see the store's address as `$s0 + 9`. A later pass still finds the product already in `$s1`,
which gives the target's `lui/addu/sb` with `%lo(B + 0x19)`.

Failed experiments that would otherwise be repeated:

None by hand. The saved best's 565 came from earlier agents' attempts, and five agents had left the same score.

What is controlled evidence and what is one function:

One function. Before writing a store's address by hand, try `prove_chain.py --families const_mul_shift_factor` on
any KMC function where cse folds a `sym + K + i * C` store into a pointer a nearby call keeps saved.
