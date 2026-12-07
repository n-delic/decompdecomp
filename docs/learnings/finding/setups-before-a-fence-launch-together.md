---
title: setups before a fence launch together
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 (-mfp32 per function)
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

Two N64 store-only functions (SN64 GCC 2.8.1, `-G0 -mips3 -O2`): a 37-instruction frame reset (global scalar stores
plus a 3-word global array getting {0, 0, 0xFF}) and a 55-instruction camera initialiser (constant stores through
`o->`, then a call). In both targets a group of constant builds (`lui/addiu` of an array, `li` of constants) sits
together, ahead of a store, far from its users. Many agents spent 400+ attempts on store orders, fences and
spellings without moving it.

Why (gcc-2.8.1 `sched.c`, read from the source; the rest is hypothesis checked by the judge): the first scheduler
works backwards and gives a single-set pseudo whose last user was just scheduled `LAUNCH_PRIORITY`
(`adjust_priority`/`birthing_insn_p`), so each constant lands right before its first use. The insn after a
`NOTE_INSN_LOOP_BEG/END` (`do { } while (0);`) depends on every register set before it (`sched_analyze_insn`'s
`loop_notes` case). Set the values in locals *before* the fence and they all become ready when the fence's first
insn is scheduled, and launch together in source order just ahead of it: the target's grouping.

The source change, and the measured result before and after (scores, the judge used):

- Frame reset: `p = A; c = 0xFF;` at the head of the join block, the run `D_..EC = 0; p[2] = c; p[1] = 0; D_..E8 = 0;
  p[0] = 0; g[1] = 0;` inside `do { } while (0);`, and `{ s32 t = src; g[0] = 0; dst = t; }` for the trailing global
  copy: 200 -> 120 -> 60 -> 0 (app judge, linked bytes identical). decomp-repair `store_run_fence_base`.
- Camera initialiser: `-mfp32` per function (target uses even FP registers only) and the stores in the target order
  as groups, each group's new constants set in locals just before its fence (four constants, fence {x70, x78};
  `kd = 0x1388`, fence {x6C, x7C, x80}; then `p = gPlayerActor; ke = 0x3E8;` and the rest): 1115 -> 55. Then
  local-alloc priorities: `x6C = one` two `do { } while (0)` deep (one outranks the 0x44C local: 55 -> 30), and
  `ke = 0x3E8` and `x94 = kd` one deep each (30 -> 0). Applied through a `compiler_experiments` trial + `suggest`.
  decomp-repair `store_group_constant_fence` gives the first step (1115 -> 955 alone).

Failed experiments that would otherwise be repeated:

- Fences over store ranges with literals only (earlier agents: 500 best on the frame reset): the constants must be
  in locals set before the fence, or each `li` still launches beside its user.
- Reusing one local for 0x44C and 0x1388 (the target holds both in `$v1`): the second set makes it non-birth and it
  is scheduled first in the block (335).
- An inline setter helper (435 on the frame reset): integrate.c substitutes constant arguments directly.

What is controlled evidence and what is one function:

The sched.c rules are read from the compiler source; the effect was measured on these two functions only. The
loop-weight wrappers are scaffolding the second match relies on.
