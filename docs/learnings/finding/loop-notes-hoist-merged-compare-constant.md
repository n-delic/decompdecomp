---
title: A do/while loop's notes let loop.c hoist a compare constant merged with same-valued stores; a goto loop with a phony-loop body keeps it in place and the refs' loop weight
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 686-instruction N64 collision loop (`-G0 -mips3 -O2 -mgas -meb -mhard-float`) walks an actor list with
`do { ... } while (p != NULL);`. Its body stores the constant 5 in three knockback blocks
(`*(s16 *)(base + 0x7C) = 5;`) and counts a global up to 5 (`if (++count == 5)`). The target loads 5 in place each time
(`addiu $v0, $zero, 5` next to its use). Ours hoisted it: loop.c treats every `set reg (const_int 5)` as a movable, and
`combine_movables` lets the SImode compare constant absorb the HImode store constants (`savings` 4, life 4). That passes
`threshold * savings * lifetime >= insn_count`, so the merged register is hoisted to the preheader, spilled by global
alloc and rematerialised in `$t6` at every use.

The source change, and the measured result before and after (scores, the judge used):

- `do { BODY } while (c);` as `loop_top: { BODY } if (c) goto loop_top;`. With no loop notes loop.c does not run on
  the loop. Alone this was worse (410 -> 807, later measured 1177 on the same state): loop.c had also kept the sine
  table's base (`la D_800881A0`) in a register, and the target reloads it from a spilled pseudo
  (`lui`/`addiu $t6` after reload).
- The same plus a pointer local holding the table, set among the declarations (`u16 *t = D_800881A0;`), with the two
  table reads through it: 410 -> 475. With the counter then written `D_801DDC38 = D_80092358++ + 0x72;
  if (D_80092358 == 5)`, 475 -> 65. By hand the other order gave 410 -> 105 -> 65. All scores are from the app's
  judge (fast_judge, recorded with `setup.py try`).
- Controlled check of the mechanism: changing one store's constant from 5 to 6 (unfaithful) broke the merge, and the
  hoist went away (410 -> 190 with the do/while kept).

decomp-repair `do_while_goto_loop` (goto loop, goto loop + table local, table local) and
`counter_post_increment_store` now propose these steps (decomp-repair #3080).

Failed experiments that would otherwise be repeated:

- Wrapping parts of the loop body in `do { } while (0)` to change reference weights: the notes split sched1's region
  and scored 2000-5000.
- The remaining 65 was a `$t0`/`$a3` swap between the box pointer and the box's x value. Local-alloc's quantity
  priority (`floor_log2(refs) * refs / life`) was 0.2727 for the box (tied to the `boxes` load, 10 refs over 110
  half-insns) against 0.25 for x (tied to its product, 5 refs over 40). None of these changed it: 59 statement orders,
  locals or narrow types for the fields, splitting the rotated values into new variables, or staging the subtraction
  through a negation. sched1 placed the same insns in the same order every time.

The fix for that swap is a weight fence. The goto loop's whole body goes inside `do { } while (0)`
(`loop_top: { do { BODY } while (0); } if (p != NULL) goto loop_top;`). loop.c calls that loop phony and moves
nothing, but flow counts every body reference at loop depth 2, as for the game's real loop. Doubling refs is not
neutral, because `floor_log2` is nonlinear: the box becomes 4*20/110 = 0.727 and x becomes 3*10/40 = 0.75. x then
takes `$a3` first, and the function matched: 65 -> 0, recorded by the app.

- Partial fences failed. Around the straight-line box block alone it scored 1085; around the whole `if` body, 430
  (the box swap fixed, but globals reordered). The fence must cover the whole body, as the real loop's depth did.

decomp-repair `do_while_goto_loop` offers this fence (`goto_loop_weight_fence`, decomp-repair #3083).

What is controlled evidence and what is one function:

The hoist and its cure are controlled (the constant change isolates the merge). That the table local stands in for the
target's spilled table base is one function.
