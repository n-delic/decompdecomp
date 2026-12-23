---
title: A 64-bit `total += osGetTime() - start` written in halves is one statement over s64 externs (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 28-instruction N64 routine: `jal osGetTime`, four `lw` of two u64 globals, `sltu`/`subu` borrow and `addu`/`sltu`
carry, two `sw`, and an unfilled `jr $ra; nop`.

Declare each 64-bit global as one `s64`/`u64` (`extern s64 total; extern u64 start;`) and write
`total += osGetTime() - start;`. The saved best spelled the borrow and carry out over `u32` words: 1370. The same
statement through casts (`*(u64 *) &total`, a struct cast, or a plain assignment) keeps the address in a register
(`addiu; 0(); 4()`): 1390. With the externs retyped: 160 under the profile without `-g` (only the epilogue differs),
0 with `-g`.

Failed: `--families all` in `prove_chain.py` from the saved best (1210 -> 910). Library rules rewrite only the body,
so the retype is on the repair list.
