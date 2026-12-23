---
title: A non-standard memcpy prototype moves the destination load after a nested strlen call (KMC GCC 2.7.2 -g)
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction N64 function that formats two numbers with `sprintf` into a stack buffer and copies each into a
global record with `memcpy(G[0] + K, buf, strlen(buf))`. KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target
loads the global pointer (`lui $s1; lw $s1`) before `jal strlen` and passes `addiu $a0, $s1, K` in `memcpy`'s delay
slot. With m2c's `M2C_UNK memcpy(s32, M2C_UNK *, s32);` the load comes after `strlen`.

The source change, and the measured result before and after (scores, the judge used):

Declare `void *memcpy(void *, const void *, u32);`. Measured with `fast_judge.py` (the app's judge), from a draft that
already had a `char buf[0x20]` and no pointer temporaries: 1793 -> 0. With the buffer still m2c's `s32` scalar:
1113 -> 426. With the temporaries kept: 1285 -> 826. The exact source was then accepted by the app.

Failed experiments that would otherwise be repeated:

On the untouched draft the prototype alone changes nothing (1247 -> 1247), and retyping the global from `s32 []` to
`u8 *[]` alone changes nothing either (1793 -> 1793). Without `-g`, a fully typed source stops at 160: only the order
of the epilogue differs.

What is controlled evidence and what is one function:

The before and after scores are controlled on one function. The mechanism (GCC treating a compatible prototype as its
built-in `memcpy` and expanding the arguments in another order) was not read in the compiler source: hypothesis. The
library chain (`prove_chain.py --families all` under `-g`) also reaches 0 from the untouched draft
(`call_operand_load_inline`, `m2c_refinement`, `ido_outparam_array_promote`).
