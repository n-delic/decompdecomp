---
title: loop.c counts insns before combine, so no-op shift pairs keep an invariant in a large loop
kind: finding
compiler: SN GCC 2.7.2 build 0001 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags: the 1,069-instruction N64 draw-list walker of
docs/learnings/finding/loop-threshold-lever-constant-lanes.md (one `do { switch (node->type & 0xF) ... } while (++i < n)`
loop, calls in every case). At 150 the saved best read a global matrix table through a block-local pointer
(`{ FMtx *tbl = gTable; guMtxCatL(..., &tbl[k], ...); }`) only so that loop.c would move one more register before the
`list + 0x800` link lane and leave the lane in the loop. That pointer was moved and spilled, so reload rebuilt the table
address in `$t1`/`$t2` where the game has it in `$v0` (the game never moved its table), and two pairs of saved registers
were swapped.

The rule (loop.c `move_movables` and `count_loop_regs_set`, read in the compiler's source): the lane moves while
`threshold * savings * lifetime >= insn_count`, and `insn_count` counts every insn between the loop notes *when loop.c
runs*, after cse but before combine. So the lever is not only "one more moved register" (threshold 50 -> 47); a loop body
longer at loop time works too: with four registers moved the lane needs `insn_count > 50 * 4 * 6 = 1200`. A signed
halfword read is already three insns at loop time (the `HImode` load and the `ashift`/`ashiftrt` pair that expand makes
of the extension). Written `((x << 16) >> 16)` it is five, and `(((int)(unsigned short)x << 16) >> 16)` four (a
zero-extending load plus the pair); combine folds both back into the single `lh`, so the final instructions are the
plain read's. Casts alone (`(s32)(s16)x`, `(s32)(s16)(u16)x`, `(s32)(s64)...`) are folded by the front end and add
nothing.

The source change, and the measured result before and after (fast_judge, the function's own compiler and flags; the
app's judge recorded the 0): from the saved best (150), together: (1) the three block-local table pointers inlined back
to `&gTable[k]` (alone 5281: the lane moves), and (2) the 63 `s16` camera-matrix factors of the transform macro written
`(((s32)((u16 *)cam->view.m[r])[c] << 16) >> 16)` (alone 150: the table pointer still moves). Together 0, exact (the
source the app recorded): 1156 -> 1219 real insns in the loop, the lane "not desirable", the table read in place in
`$v0`, and the `$s7`/`$fp` and `$t1`/`$t2` swaps gone with it. `(((s32)(u16)cam->view.m[r][c] << 16) >> 16)` (1219
insns) and `((cam->view.m[r][c] << 16) >> 16)` (1282 insns) are exact too. decomp-repair
`halfword_factor_shift_extend` writes every signed halfword factor of a product (in the function and its file's macros)
both ways, and `halfword_shift_table_inline` offers it with every block-local table pointer read in place, as one child.

Failed experiments that would otherwise be repeated: the casts above (identical RTL); lane spellings (`gList.link[n]`,
`gList.link[n + 1]` instead of the pointer-cast lanes: identical dumps). The about 60 lane spellings, list pointers and
scratch-pointer placements listed in the earlier finding still hold.

What is controlled evidence and what is one function: one function. The insn counts and moved / "not desirable" lines
come from cc1's `-dL` dump of each variant; whether the game's own source had shift pairs, another spelling that combine
folds, or something else that lengthened the loop at loop time is unknown: the exact source is a faithful program that
reproduces the count, not a recovered original.
