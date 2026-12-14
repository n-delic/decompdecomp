---
title: sn281 indexed table loop with slot clear
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 71-instruction N64 controller-pak setup loop (`osContInit`, then four passes of `osPfsInitPak`) that clears two
global `s16` tables, tests a bit of the returned pattern and the controller status, and fills two `s32` tables. Saved
under KMC GCC 2.7.2 at 170 with m2c's six stepped pointers. The tell for SN GCC 2.8.1 was every loop pointer built as
`lui $v0, %hi(X); addiu $sN, $v0, %lo(X)`: 2.8's split addresses put the high part in a temporary, while KMC 2.7.2's
`la` macro builds it in the destination register.

The source change, and the measured result before and after (scores, the judge used):

1. Second table clear moved above the bit test (the target has it in the branch's delay slot): 170 -> 110 (KMC).
2. `compiler_experiments`: SN 2.8.1 `-G0 -mips3 -O2` scored 582 on the pointer form; KMC stayed best for it.
3. The loop written as plain `for (i = 0; i < 4; i++)` over arrays (`D[i]`, a 0x68-byte record array for the pak
   files, a `{u16 type; u8 status; u8 errno}` status array): 0 under SN 2.8.1 (2041 under KMC). Applied with
   `suggest(trial_id)`.

Permuter path: from the saved best under SN, `counter_companion` reaches 60; the new
`exit_guard_global_store_hoist` (decomp-repair #3220) on that child is exact.

Failed experiments that would otherwise be repeated:

- The array form under KMC 2.7.2 (2041): KMC combines the same-stride givs into one index register.
- Reading the status word into a temporary before the tests (1800 KMC, 120 SN).

What is controlled evidence and what is one function:

One function. The address-split tell (`lui $v0` temporaries for every pointer) is a general SN 2.8.1 vs KMC 2.7.2
difference worth checking first.
