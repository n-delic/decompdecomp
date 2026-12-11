---
title: Camera trail updater: fence opened one statement late, one pointer for two objects
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 per-frame updater of 518 instructions, SN GCC 2.7.2 (`sn-n64-272-0001`, `-G0 -mips3 -O2 -mgas -meb
-mhard-float`, the function's own profile; unchanged). It copies the player position into an animation object, then
in a second block turns a camera object toward the player, appends the player position to a 100-entry trail ring
(`trail[idx].x/y/z = ...; idx++; if (idx >= 100) idx = 0;`) and reads the camera target back from the trail. The
target keeps both objects in `$s0` and the player position's address in `$s1`.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`), confirmed by the app's `compile_and_diff` (matched, linked bytes identical).

1. 165 -> 105: the search's `do { ... } while (0);` fence opened at `if (idx >= 100) idx = 0;`. A loop note makes the
   insn after it depend on everything before it (`sched.c`), so the wrap test's `slti` could not rise above the
   trail's z store. The `if` moved out above the fence (the fence's end kept where it was, before the
   `cam->target.y` branch): the slti rows went away. Removing the fence entirely was worse (300): its end still holds
   the `cam->target.x` store out of the branch's delay slot. decomp-repair `fence_compound_edge_out` (`fence_edge_move`
   moves only plain expression statements).
2. 105 -> 0: the remaining rows were the player x load (`lw $v0, 0($s1)`) hoisted above the camera angle store
   (`sw 0x14($s0)`), which put it in `$a1` and the angle in `$a2`. `init_alias_analysis` (`sched.c`) gives a pseudo set
   once with a `REG_EQUAL` symbol its known value, and `memrefs_conflict_p` then sees two different symbols, so the
   load and the store did not conflict. Writing the two block pointers (`Anim *anim = &gAnim;` and
   `Cam *cam = &gCam;`, identical layouts) as one function-level pointer assigned at each block's head makes it set
   twice: no known value, the load depends on the store and stays below it, in `$v0`. That edit alone scored 105; the
   saved best's `(unsigned short)` casts on the trail index (`array_index_width`'s shape, which had been holding the
   load down through the extra `andi`) had to go in the same step (alone: 220). decomp-repair
   `sibling_block_pointer_share` offers the merge and the merge with those casts dropped (written `((Cam *)anim)->x`
   for the second object, which also judges 0).

Controlled: from the saved best (165), `fence_compound_edge_out`'s child judges 105 and
`sibling_block_pointer_share`'s second child of that judges 0 (its first child, the merge alone, 105).

Failed experiments that would otherwise be repeated:

- Per-use index casts, `(u32)`, `idx % 100`, a local `s32 idx`, a `Trail *t = &trail[idx]` pointer (1460) and
  `(trail + idx)->x` (1460): none moves the x load; it is alias analysis, not the index.
- The x through `D_801E1998.x` instead of `(&D_801E1998)->x`, `+= 1` for `++`: identical (220).

What is controlled evidence and what is one function:

One function. The scheduler rules (loop-note dependence, known values of once-set pseudos) are read from the SN64
GCC 2.7.2 `sched.c` in the toolchains' source folder; that the original reused one pointer variable is a hypothesis
from the shared `$s0` and the identical struct layouts.
