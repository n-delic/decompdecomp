---
title: A delay-slot copy above a guard makes its register live at an earlier branch's target
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 (GCC 2.7.2 reorg; KMC 2.7.2 identical)
evidence: controlled
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 99-instruction slot-menu cursor step (SN 2.7.2 `-G0 -mips3 -O1 -mgas -meb -mhard-float`), stuck at 10 for many
agents: the bound test `beqz $v0` had `sll $v0,$a0,4` (the index scale) in its slot in the target, but every source
gave either `sll $a2` (scale computed before the compare, live across it) or, with the scale in the arm, a slot filled
from the branch target (`sll $v0,$s0,24`, 220). The saved best had m2c's `do { v0 = a1 + 1; } while (0);` copy above
each `if (a0 < 0) goto L6BC;` and above the fall into `L6BC: a1 = v0;`.

Why (traced in the native KMC cc1 under lldb, breakpoints on `mostly_true_jump`, `fill_slots_from_thread` and
`mark_target_live_regs`; the same source in a 12-line toy reproduces it): the beqz is predicted not taken, so reorg
tries the fallthrough first, and that fails because `mark_target_live_regs` reports `$v0` live at the target. The
target's first insn sets `$v0`, so the block's own scan clears it; it is put back by a `(use (insn))` that
`update_block` left when `fill_simple_delay_slots` moved the later copy `v0 = a1 + 1` backward into the next `bltz`'s
slot: `mark_target_live_regs` adds everything such a USE sets, whatever came first. A copy stolen from a branch's
*target* thread leaves no USE (`INSN_FROM_TARGET_P`). So the copy belongs after the label: `L6BC: v0 = a1 + 1;
a1 = v0;`, which reorg copies into each `bltz` slot from the target and redirects the jumps past it (the target's
`bltz ... .L8023E6BC` with `addiu $v0,$a1,1` in the slot and the same insn at E6B8).

The source change, and the measured result before and after (scores, the judge used):

- saved best (early scale, three slot copies): 10
- copies sunk to the label only: 50 (`fast_judge`)
- copies sunk and the cached scale `scaled = (u32) a0 << 4` written where it is used (`a0 * 0xF` in the arm): 0, app
  judge byte-identical. prove_chain from the sunk state finds the second step with `reload_temp_inline`.

decomp-repair `label_copy_sink` writes the copies once after the label (only when every `goto L` and the fall into
`L` follow a copy in its block, the operands are not written on the way, and every other path writes the variable
again before reading it) and offers each `reload_temp_inline` child of the result as `label_copy_sink_inline`,
since the sink alone scores worse.

Failed experiments that would otherwise be repeated:

Before the trace: `&&` conditions, gotos per failure, `do { } while (0)` around the tests, the scale in five
different locals (`v0`, `off`, a fresh one), `off += a0 * 15`: all kept the target fill. Earlier agents' notes list
55 scale spellings, SN profiles and `-fno-schedule-insns{,2}`.

What is controlled evidence and what is one function:

The USE mechanism is read from reorg.c and observed in the debugger on a toy (a backward-goto loop whose copy
`v = x + 1` sits before `if (a < 0) return v;`): with the loop the earlier `beq` fills from its target, without it
from the fallthrough. The match is one function.
