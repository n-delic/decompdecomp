---
title: loop.c moves a constant address only while few registers were moved before it
kind: finding
compiler: SN GCC 2.7.2 build 0001 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags: a 1,069-instruction N64 draw-list walker (one
`do { switch (node->type & 0xF) ... } while (++i < n)` loop with calls in every case). Two cases append to a linked list
held in one global struct (`u16 head[0x400]; u16 link[0x1000];`): the game builds each lane address as `addiu $v0,
$s6, 0x800` / `0x802` right before its store, `$s6` holding the list base, moved out of the loop. Every spelling that
kept the lanes as constants (`(&gList.link[0])[n]`, `((u16 *)&gList.link[1])[n]`, a block-local `u16 *lane =
&gList.link[0]`, a pointer local for the list) let loop.c move the `0x800` lane into a saved register, which spilled
the matrix pointers instead.

The rule (loop.c `move_movables`, read in the compiler's source; the `-dL` dump prints each decision): an invariant
moves only while `threshold * savings * lifetime >= insn_count`. `threshold` starts at `(loop_has_call ? 1 : 2) * (1 +
n_non_fixed_regs)` (62 here) and drops by 3 for every register moved, in the order the movables appear in the loop;
matched movables (`combine_movables`, the same constant set once each) add their savings and lifetimes. The `0x800`
lane: 4 matched sets, lifetime 6, 1156 real insns in the loop. With 4 registers moved before it (the scratch pointer,
two stack-matrix addresses, the list base) the threshold is 50 and `50*4*6 = 1200 >= 1156`: moved. One more moved
register before it (threshold 47, `1128 < 1156`) and it stays in the loop, the game's shape.

The source change, and the measured result before and after (fast_judge, the function's own compiler and flags):
from the saved best (5460), together: the constant-address pointer locals inlined (`gList.head[id]`,
`(&gList.link[0])[n]`), the scratch matrix pointer set at the top of the loop body and declared with the function's
locals, and one `&gTable[k]` call argument read through a block-local `FMtx *tbl = gTable;`: 722 (670 with an unused
`s32 sp118[2]` pad removed). Then the case-9 locals in the order dx, dy, dz, scale, ax, ay, az: 150. Each step alone was
worse (5460 -> 6771 with the lanes inlined, 5559 with the table local alone), so decomp-repair's
`loop_hoist_threshold_shapes` offers them as one child (`loop_hoist_lever_chain`) beside each step alone
(`constant_address_local_inline`, `loop_top_pointer_init`, `loop_body_table_base_local`). Controlled: from the saved
best the chain child scores 722, and prove_chain with existing families (dead_loop_length, independent_statement_swap,
assignment_run_move, same_line_store_reverse) takes it on to 182.

What still differs at 150 (registers only): the table local is moved and spilled, so reload rebuilds the table address
in `$t1`/`$t2` where the game has it in `$v0` (the game did not move its table: its fifth moved register is something
else), the two stack-matrix pointers swap `$s7`/`$fp` (their global.c priorities, `floor_log2(13) * 13 / live`, round to
430 and 431 with live lengths 905 and 904; equal at 906/905 or 908/907), and the loop-end reloads of `i` and `n` swap
`$t1`/`$t2`.

Failed experiments that would otherwise be repeated: about 60 lane spellings (pointer arithmetic, `link + n`, index
first, block-scoped lanes, lanes assigned in each arm) all moved the lane; a list pointer local before or at the top
of the loop (lanes fold into `sh 0x800(...)`); `do { } while (0)` around the macro (loop.c calls such loops phony and
skips them); dead locals at the loop top (deleted by cse before loop.c); an `&spD8` argument for one scratch use (a
hard-register argument, never a movable); a `s32 *out = sp10` pointer (cse folds the frame address back into the
stores); a vector global's pointer local at the loop top (moves first, so the preheader order changes); sharing the
`else` of both list appends with a `goto` (cse then derives the second lane from the first, lifetime 8).

What is controlled evidence and what is one function: one function; the threshold arithmetic matches every
moved / "not desirable" line of the `-dL` dumps of about twenty variants.
