---
title: A stored zero the target loads before a call into a saved register is a local assigned before the call
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: four 28-instruction sibling constructors in a GBA
game, `old_agbcc -mthumb-interwork -O2`, all saved best 245. Each calls an allocator, stores the result and a callback,
and, when a flag byte of the new object is set, zeroes three of its bytes. The target pushes one saved register more and
has `movs r5, #0` before the call, then `strb r5` three times; ours had `movs r0, #0` inside the guarded block.

The source change, and the measured result before and after (scores, the judge used): the three literal stores written
through one local assigned before the call (`int zero; zero = 0; p = alloc(..); ... p->a = zero;`). 245 -> 0 on all four
in the app's judge worker; `int`, `u8` and `s8` locals all gave 0 on the first. Family: decomp-repair
`literal_local_before_call`: its one
child from each of the four saved bests (m2c's `0U`, `0`, `0`) judged 0, and the app recorded all four as matched.

Failed experiments that would otherwise be repeated: the saved best's trials with `constant_store_local` assign the local
beside the first store, after the call, which cannot give a saved register.

What is controlled evidence and what is one function: the same edit closed four siblings (one shape, four functions).
Why the compiler keeps the register rather than re-materialising the constant is not checked in its source.
