---
title: an early volatile probe read by the global's address, the pointer set where it is used, and a plain extern so reorg fills the slot (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 98-instruction N64 menu-mode handler,
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It touches a hardware-ish halfword global `G` three times: a discarded
read at entry (`lui $v1, %hi(G); addiu $v1, $v1, %lo(G); ...; lhu $v1, 0x0($v1)`, dead), a copy in the block after the
first `if` (`lui $s0, %hi(G); addiu $s0, $s0, %lo(G); lhu $v0, 0x0($s0)`), and another dead read through `$s0` at the
head of a later arm (`bne ...; move $v0, $zero; lhu $v0, 0x0($s0)`, `$v0` overwritten next). m2c's draft hoisted
`p = &G;` to the top with `t = *(volatile u16 *)p;` and had no statement for the third read; the first branch's slot
also differed (target `bnez $v0; addiu $a2, $zero, 1` from the fall-through, ours the probe `lhu` that gas moved in).

The source change, and the measured result before and after (app judge-worker, confirmed with `compile_and_diff`):
1. the missing third read, `(void)*(volatile u16 *)p;` as the arm's first statement: 495 -> 395 alone;
2. the early read by the global's own address, `(void)*(volatile u16 *)&G;`, and `p = &G;` moved to the line before
   its first later dereference (after the `buttonsPressed` store; one line earlier is 305): 395 -> 120. decomp-repair
   rule `volatile_probe_pointer_sink` (#4172) writes exactly this child;
3. `extern volatile s32 nextMenuState;` (the draft's) as a plain extern: 120 -> 0 (`volatile_global_plain`). The
   fall-through of the first `if` opens with the `nextMenuState` load and then `li $a2, 1`; reorg.c's
   `fill_slots_from_thread` skips the two-word load, but a skipped *volatile* load puts `volatil` in its `needed` set and
   `resource_conflicts_p` then refuses every later insn, so the slot stays empty for gas to fill. The converse of
   docs/learnings/function/kmc-volatile-timer-load-keeps-branch-slot-nop.md (there the volatile was the fix).
The stray m2c argument on the matched no-argument callee (`f(G2)`) and the draft's `do { } while (0)` fence made no
difference once 1-3 were in.

Failed experiments that would otherwise be repeated: the pointer at the top with all three reads through it (465);
all three reads by address with a plain middle copy (1284: cse no longer shares `$s0`, the frame shrinks to 0x18);
earlier notes: the pointer after the `if` with the first read plain (849), an `arg1` copy (495).

What is controlled evidence and what is one function: one function; the reorg behaviour is read from reorg.c
(`fill_slots_from_thread`, `resource_conflicts_p`) and agrees with the earlier entry's case.
