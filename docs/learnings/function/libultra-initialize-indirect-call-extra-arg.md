---
title: libultra osInitialize (KMC build) 2500 -> 0, reference source plus an indirect call's stale third argument
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 204-instruction N64 boot routine (named initBootHardware in the project, libultra's `osInitialize` from a
pre-J KMC-built library): four exception-vector copies, the clock-rate read and `* 3 / 4` division through
`__udivdi3`, the TV-type clock, and the KMC PARTNER monitor block (`0x4B4D4300` at `0xBFF00000`, a 0x2000-byte copy,
a jump to `monadr + 8`). The function's profile was sn-n64-272-0001 -O1 with a saved best of 2500 after 211
attempts; the brief's neighbour survey said 9 of 9 neighbours were gcc-2.7.2-kmc -O2. The saved best under kmc -O2
scored 3348 (worse than -O1's 2070), so the closer attempt the app kept was at -O1, the wrong level.

The source change, and the measured result before and after (scores, the judge used):

Written from `ultralib-source/src/os/initialize.c` (the toolchains folder has it) with two version differences seen
in the target: the KMC block copies 3 + 4 words (`*dst++ = *src++` four times after the `src += 2; dst += 2`), and the
exception vector is `func_8007F720` (`__osExceptionPreamble`, the PARTNER preamble 16 bytes after it). Under kmc -O2,
fast_judge: hand-built vector stores through `&D_80000000` with an `addiu` -> constant `(__osExceptionVector *)
0x80000000` (relocation display aside, these are the same bytes); the 0x180 block through its own walking pointer
(a pointer shared with the copy loop is a global pseudo and took `$v1` instead of `$v0`): 520 -> 715; the copy loop's
initialisation in the target's order (`dst`, counter, `src`): 715 -> 200; the indirect call `fnc(0x4B4D4300, 0)` with
two arguments instead of m2c's three (`..., monadr`: `$a2` only still held the jump address): 200 -> 0. The third
argument tied a pseudo to `$a2` and moved the division's carry scratch from `$a2` to `$t0` three blocks earlier,
which looked like a sched1 priority problem (the `a2/a3 = 4` load hoisted above the multiply) and was not one.
Applied with compiler_experiments + suggest(trial_id): matched, best 0.

The last step is now the Rust family `indirect_call_arity` (decomp-repair #2798): from the 200 source it emits the
one child, judged 0. All 372 existing families on that source (with the asm) gave nothing better than 200.

Failed experiments that would otherwise be repeated:

- `-fno-schedule-insns` fixes the division alone but folds `stat` (`0xBFF08004`) into the load and leaves the
  `osResetType` load after the stores (3143); not the build.
- `-O1`, `-O3` (same as -O2), `-mips2`, SN 272-0001 -O2 (2490), declaration-order permutations (720 spellings, all
  identical), an explicit `unsignedDiv64(x * 3, 4)` versus `/ 4` (identical).
- `.set __udivdi3, unsignedDiv64` top-level asm is refused by the judge; `/ 4` links to the game's `__udivdi3` anyway.

What is controlled evidence and what is one function:

One function. The extra-argument effect on a distant block's allocation is a single observation; the family's unit
tests are controlled.
