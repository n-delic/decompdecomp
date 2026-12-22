---
title: A main loop's counter reloaded in the closing jump's delay slot is a volatile ++ (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 37-instruction N64 game thread's main loop: `while (1)` over a few calls, a byte flag choosing one of two call runs,
and a word frame counter stepped by one at the end of the second run. The target stores the counter and loads it again
into a register nothing reads, the load in the delay slot of the `j` that closes the loop:
`lw $v0, %lo(G)($v0); addiu $v0, $v0, 1; lui $at, %hi(G); sw $v0, %lo(G)($at); lui $v0, %hi(G); j .L; lw $v0, %lo(G)($v0)`.
The m2c draft (`extern s32 G; ... G += 1;`, a `goto` loop) had every other instruction right.

The source was `extern volatile s32 G; ... G++;` (`++G;` alike) in a `while (1)` loop with `continue` for the first run.
In the app's isolated judge, from the draft's 760 (which also charged five words past the dead epilogue, see below):
`volatile` with `G += 1;` 760, `G = G + 1;` 760; `G++;` or `++G;` without `volatile` 760; `volatile` with `G++;` or
`++G;` 500, the reload in place and the rest exact. This confirms, for a word global and for `++`, what
kmc272-volatile-predecrement-readback.md measured for a byte and `--`: GCC 2.7.2 reads a volatile back after a pre- or
post-increment, not after a compound assignment. Reorg then moves the reload into the closing jump's slot.

The last 500 were not C: the function's extent ran five words past the dead epilogue (`nop` x3, then 0x00000080 and
0xFFFFFFFF, unreached, before more `nop`s and the next function). `propose_change` `adjust` to the epilogue's end made
the same C exact (0, confirmed matched by the app). `get_boundary_evidence` had reported no incomplete end; that is on
the repair list as an app request.

Failed experiments that would otherwise be repeated: the `-O2 -g3` profile the brief offered (660 recorded for the plain
draft) is not needed; the function's own profile is right.

What is controlled and what is one function: the six increment spellings were judged on the same function with one
judge, so the `++`/`+=` difference under `volatile` is a compiler fact here. One function. decomp-repair rule
`extern_step_volatile_readback` offered both edits as one child only for a reload right after the store; #4217 lets one
`j`/`b` line sit between the `lui` and the load, and its child from the m2c draft judged 0.
