---
title: a counted for loop gives an 8-byte larger frame than m2c's guarded do-while under -g
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
a 268-instruction N64 game-mode set-up function, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The frame is
`addiu $sp, $sp, -0x28` with `$ra`, `$s1`, `$s0` saved from `0x18`; m2c's draft gave `-0x20` with them from `0x10`,
and a loop `if (n != 0) { p = a; j = 0; do { f(j, p); p += S; ...; g(i); i += 1; j = i; } while (i < n); }`.

The source change, and the measured result before and after (scores, the judge used):
`for (i = 0; i < n; i++) { f(i, p); p += S; ...; g(i); }` gave the target's frame and `move $a0, $s0` (local judge);
with the loaded call argument and the right pointer step the function went 363 to exact.
`guard_counter_compare` then `loop_index_inline` reach the same from the fixed step (13 -> 0).

Failed experiments that would otherwise be repeated:
none; no unused local or padding was needed for the 8 bytes.

What is controlled evidence and what is one function:
one function. The loop rewrite alone changed the frame; which pass reserves the 8 bytes was not isolated.
