---
title: a stray local call argument and a ternary arm order in a flag toggle
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 42-instruction leaf-like updater, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`: a flag bit guards
`active = arg1 == 0 ? arg2 != 0 : arg2 == 0;`, stored in an 8-byte record `{ s32 active, x; }` indexed by a `u16`, then a
counter is stepped up or down and one callee is called when `x` is zero. The target never writes `$a1` before the `jal`.

The source change, and the measured result before and after (scores, the judge used):

The machine draft passed `active` as a second argument the target never sets up and read `x` through a second symbol at
the array's address plus 4. A typed rewrite was exact at the first compile (260 with the ternary arms the other way
round, `bnel`/`beql`; 760 under the profile without `-g`). From the draft (750 under `-g`): dropping the argument alone
is worse (790), then the arm order (530), then both fields as members of one `extern` record array and the pointer as a
record (0, the app's judge).

Failed experiments that would otherwise be repeated:

With the two-argument call, both arm orders and the ternary compile to identical instructions (750), so no spelling of
the arms shows until the argument is gone.

What is controlled evidence and what is one function:

One function. The record extern was checked by the judge; that the alias rule between a struct member and a scalar
counter is what lets the load move above the counter's store is an inference, not traced in the compiler.
