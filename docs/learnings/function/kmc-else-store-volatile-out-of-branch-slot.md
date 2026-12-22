---
title: an else arm's store the target keeps out of the branch's delay slot is volatile (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 111-instruction N64 input-axis update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It has two blocks of the
same shape. Each stores a float field: a scaled axis value in one arm, otherwise `1.0f` or `0` from a button mask.
The target lays out each flag test as `beqz $v1, L; nop; lui $at, 0x3f80; mtc1 $at, $f0; nop; j E;
swc1 $f0, 0x71c($s0); L: sw $zero, 0x71c($s0)`: the `beqz` slot stays empty and the zero store stays after the `j`.
The natural `if (m & t) { F = 1.0f; } else { F = 0.0f; }` gives `beql $v1, $zero, E; sw $zero, 0x71c($s0)`: reorg
steals the else store into an annulled slot and the `j` disappears.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (an earlier agent's nested `else { if (!(m & t)) {0} else {1} }` and early `return`s): 780.
- Both blocks as plain `else if (m & t) { F = 1.0f; } else { F = 0.0f; }`: 920. The block layout is now the
  target's, and only the slot fill differs.
- Each else arm's store through a volatile lvalue (`*(volatile f32 *)((s8 *)arg0 + 0x71C) = 0.0f;`): 0. With only
  one block changed, 460. `fast_judge.py`, then the app's `compile_and_diff`: byte-identical, recorded as matched.

Why: reorg.c `fill_eager_delay_slots` -> `fill_slots_from_thread` takes the first insn of the branch target's thread
unless it conflicts with a resource set, and `resource_conflicts_p` returns 1 whenever either set is `volatil`. A
volatile store never goes into any delay slot. So the then arm's store must stay plain, because the target fills the
`j`'s slot with it, and the `bc1tl` slot store earlier in each block must stay plain too.

decomp-repair rule `else_store_volatile_out_of_slot` (#4219) writes this from the plain if/else form. Its guard is a
`j` whose slot stores to the same offset and base register as the store right after it.

Failed experiments that would otherwise be repeated:

- Writing the zero arm as `F32_AT(..) = 0.0f` instead of an int store: no change. Flipping the arms with `!`: 780.
  Neither changes the slot fill.
- `prove_chain.py --families all` from the 780 best reached only 640 (`exit_run_outline`, a goto tail), not the
  match.

What is controlled evidence and what is one function:

The reorg rule comes from the compiler source and holds for every GCC 2.x MIPS build. The volatile reading of the
field is one function. The game's own type is unknown: a volatile-qualified write through a macro or another pointer
would give the same bytes.
