---
title: m2c's wrap-around index search loop is one index variable with its invariant step computed first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: a 20-instruction N64 racing game colour-index cycler,
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It steps a byte global's index by `arg0 ? -1 : 1` (`sltu; negu; ori`),
wraps below 0 to 15 (`bltzl` with the `li` in its slot) and at 16 to 0 (branch-free: `slti; negu; and`), and repeats
until a bit of a halfword mask (`lhu 0x1C` of a pointer global, `srav; andi; beql`) is set; it returns the index. The
target keeps the index in `$a1` throughout and computes the step before the global's `lb`. The m2c draft (saved best,
240) wrote a second variable, `var_a1_2 = var_a1 + temp; if (var_a1_2 < 0) var_a1_2 = 0xF; var_a1 = var_a1_2;
var_a1 &= -(var_a1_2 < 0x10);`, with `temp = -(arg0 != 0) | 1;` inside the loop: an extra `move $a1, $v0` after the
`bltzl` (the stepped value in `$v0`) and the `lb` scheduled before the step.

The source change, and the measured result (app's judge, `fast_judge.py`, then `compile_and_diff`: matched, 0):
- the second variable merged into the index (every `var_a1_2` read as `var_a1`, the copy dropped): 240 -> 120, the
  `move` gone, only the `lb` pair before the step left;
- the step moved above the index's first load (`temp = ...; var_a1 = gColorIndex; do { ...`): 240 -> 120 alone;
- both: 0. A plain rewrite (`step = arg0 ? -1 : 1; i = gColorIndex; do { i += step; if (i < 0) i = 15; if (i >= 16)
  i = 0; } while (!((*(u16 *) ((u8 *) gLookupTableA + 0x1C) >> i) & 1)); return i;`) judged 0 with `-(arg0 != 0) | 1`
  or the ternary, and with `if (i >= 16) i = 0;` or `i &= -(i < 16);`: they compile alike.
- decomp-repair rule `wrap_index_step_merge` (PR #4129) offers both edits as one child from the m2c draft; that child
  judges 0. The step left in the loop is hoisted by loop.c after the index's load (hypothesis from the rows: the
  hoisted insns go to the loop's preheader after the code already there).

Failed experiments that would otherwise be repeated: `prove_chain.py --families all` from the saved best with the pinned
library (0.6.716): 303 children, none below 240. The current library build (main 9480177b) proposed 52 children from
the saved best (none below 240) and none below 120 from either half-edit; `temporary_hoist` offers the step hoist from
the draft but not from the merged form, and nothing merges m2c's split wrap variable.

What is controlled evidence and what is one function: one function; each edit was measured alone and together on the
same source (240 / 120 / 120 / 0), everything else identical.
