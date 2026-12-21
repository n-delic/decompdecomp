---
title: A float field store and a literal store after it keep their order only as a volatile pair (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 9-instruction N64 record reset (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) stores three zero words, `1.0f`, and
a short `1` through its argument. The target is `lui $at, 0x3f80; mtc1 $at, $f0; li $v0, 1; sw $zero x3; swc1 $f0,
0x71c($a0); jr $ra; sh $v0, 0x720($a0)`: the literal's `li` sits at the top and the stores keep source order. m2c's
saved best had a `do { ... } while (0);` fence closing between the float store and the short store, which scored 60.

The source change, and the measured result before and after (scores, the judge used):

The last two stores written through volatile lvalues, with the fence opened:
`*(volatile f32 *)((u8 *)arg0 + 0x71C) = 1.0f; *(volatile s16 *)((u8 *)arg0 + 0x720) = 1;` (the app's judge and
`fast_judge`, 60 -> 0). The reason is in sched.c. Two plain stores at different offsets from one register never depend
on each other (`memrefs_conflict_p`). The float store's `mtc1` latency (priority 3, `-dS`) makes the backward
scheduler put it last, so plain C puts the `sh` before the `swc1` (120). The fence keeps the order but splits the block
at its loop note, and the literal's `li` stays below it (60). Two volatile references depend on each other
(`MEM_VOLATILE_P` on both), so the order holds inside one block and the `li` is free to rise. Also exact, and kept as
alternatives: a `s16 one;` local set to 1 inside the fence and stored after it (0), and both fields declared `volatile`
in a record typedef (0).

decomp-repair rule `field_store_pair_volatile_pin` (PRs #4025, #4027) offers the pin. A first site opens a fence that
closes between the pair, in the same child. `volatile_access_pin` skips store-store pairs and resets at a brace, so it
never offered this pair.

Failed experiments that would otherwise be repeated:

All 120 orders of the five stores (record typedef, no fence): 120 each, identical instructions. `volatile` on the short
store alone: 120. A fence around only the float store: 280. Fences split after the first store or before the last two:
180. With the fence kept, constant locals give 0 when the `s16` local is assigned inside the fence, or when both an `f32`
and an `s16` local are initialised at their declarations. The `s16` local alone, initialised at its declaration, gives
120.

What is controlled evidence and what is one function:

One function. The scheduler explanation was read from the `-dS` dump (`passes.py --sched-verbose`) and sched.c's
dependence tests. It has not been tested on a second function.
