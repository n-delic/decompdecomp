---
title: a low-half local shared by two loops unties it from its andi, and an in-place shift keeps sched1's order (20 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 303-instruction N64 display-list builder (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) with two loops that
pack texture coordinates: `su = (s32)u; sv = (s32)v; w1 = (su << 16) | (sv & 0xFFFF);`, `s32 su, sv;` declared in
each loop. At 20 the only rows left were `mfc1 $a1; andi $v0,$a1,0xffff` in the target where ours had
`mfc1 $v0; andi $v0,$v0,0xffff`, in both loops.

Why: `sv` was set once, died at the `and` and lived in one block, so local-alloc's `combine_regs` tied it to the
`and`'s result (one quantity, one register). A pseudo that is not block-local (`reg_qty = -1`) is never tied.

The source change, and the measured result before and after (scores, the judge used):

- `s32 sv;` once at function scope, shared by both loops: `sv` is global and gets `$a1`, but it is now set twice,
  so its trunc insn is no longer "birthing" in sched1's `adjust_priority` (a birthing insn's priority is raised to the
  block maximum) and the `v` chain is scheduled ahead of `u`: 20 -> 1530.
- Plus `su <<= 16; w1 = su | (sv & 0xFFFF);` (the shift in place): `su` is also set twice, both conversions lose the
  raise together, the `u` chain goes first again: 20 -> 0 (app judge, byte-identical).
- The in-place shift alone (sv local): 810.

Failed experiments that would otherwise be repeated:

- A function-scope `lo = sv & 0xFFFF` shared by both loops (and-result global instead of `sv`): 2230 (the and insn
  loses its birthing raise instead and the v chain moves first).
- Both `su` and `sv` at function scope: 1430; `su` only: 1305; float `u, v` at function scope: 160+.
- `sv` as s16/u16/u32, `(u16)sv`, `sv &= 0xFFFF`, every statement order: 20 or worse (previous agents).

What is controlled evidence and what is one function:

One function, but the mechanism (tie needs a block-local, once-dying pseudo; set-twice pseudos lose sched1's
birthing raise) is read from gcc 2.7.2's local-alloc.c and sched.c. decomp-repair family `sibling_block_pack_share`
proposes the pair together, since each edit alone scores worse and a greedy chain never takes it.
