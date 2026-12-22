---
title: A pointer global that is also a record array's first member is read as G[0].p, not *G (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's name-roster filler (194 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`).
The first loop copies each player's name into a save record. Then, until there are 8 entries, it copies a
random name and retries while the name repeats an earlier entry's or a check call refuses it. After that it fills
the entry's fields from two calls. The save record is `save->b[mode].e[i]` (8 entries of 0x18 per mode at +0x3C). The
pointer `save` is a global, and the same symbol is element 0 of a 0x30-byte record array. The first loop reads that
array's first member: `lui $a1, %hi(G); addu $a1, $a1, $s1; lw $a1, %lo(G)($a1)`, with `$s1` stepped by 0x30. The
inner retry loop reads the save pointer as `lw $a1, 0($s6)` with `&G` hoisted into `$s6`. The other blocks reload it
with `lui; lw %lo(G)`.

The source change, and the measured result before and after (scores, the app's judge through `fast_judge.py`):

- The saved best (a permuter's raw byte offsets, `extern s32 G`): 3835.
- A typed clean rewrite with `extern Save *G;`, `G->b[mode].e[i]...` and the loop's read as `((Ref *) &G)[i].p`: 2519.
  The loop's read hoisted `&G` into a register (`lw ($s1)`), and the inner loop did not.
- `extern Ref G[];` (`typedef struct { u8 *p; u8 pad[0x2C]; } Ref;`), the loop's read `G[i].p`, and every other use
  of the pointer `((Save *) G[0].p)->...`: 95. Only the block after the random-name call still differed.
- `ok = 1;` moved from before `copyString(dst, pickRandomEntry())` to just after it: 0. reorg still puts its `li`
  in the `jal`'s delay slot. The library's `statement_sink_past_call` finds this step (prove_chain from the 95 state).

Failed experiments that would otherwise be repeated:

- Array declaration with the plain uses read as `(*(Save **) G)->`: 1950. The record-member read is what matters,
  not only the declaration.
- Scalar declaration (`Save *G` or `u8 *G`) with the cast loop read: 2424 once the flag is sunk.
- A local for the random name (`name = pickRandomEntry();`), or a `u8 *` return type on the callee: 95, no change.

What is controlled evidence and what is one function:

One function. That the member read changes the hoisting (likely MEM_IN_STRUCT_P on the load) is a hypothesis, not
read in the compiler's source. Repair-list request 1797956110-4a34 asks for the declaration-plus-uses rewrite
(a sibling of 1797915265-345a).
