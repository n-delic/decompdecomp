---
title: A goto loop inside a one-shot do/while(0) is weighted like a loop but never hoisted from (SN GCC 2.7.2 -O1)
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's track-tile drawer (256 instructions, SN GCC 2.7.2 `-G0 -mips3 -O1`): an 11x11 double loop over a
slot's cell table that draws each tile with a call, writes four vertices per tile and flushes every eight tiles. Eight
values are spilled to stack slots (reloaded through `$t1`), the rest sit in `$s0`-`$s7`/`$fp`. The target computes the
cell-table pointer, the row offset, the row's Y term and the two vertex-array bases at the head of every outer
iteration (not once before the loops), and its saved registers go n, col, count, row, half, rec, size, the two bases,
with the texture cursor spilled.

The rule (flow.c, loop.c, global.c of the SN 2.7.2 source in the toolchains folder):

- flow.c weights every reference by the loop depth it counts from the `NOTE_INSN_LOOP_BEG`/`END` notes
  (`reg_n_refs += loop_depth`), and global.c orders pseudos by `floor_log2(refs) * refs / live_length`.
- loop.c's `scan_loop` skips a loop whose first insn after `NOTE_INSN_LOOP_BEG` is not a `CODE_LABEL`: "Loop from A
  to B is phony". A `do { } while (0)` whose start label is unused (jump.c deletes it) and whose body starts with an
  ordinary statement is such a loop.
- So a backward-`goto` loop written inside `do { first_statement; label: ... if (c) goto label; } while (0);` gets
  the loop-depth weight for every pseudo used in it (the outer loop's counters now outrank the inner loop's values the
  way a real nested loop would rank them) while loop.c never hoists an invariant out of it. A plain goto loop gets no
  weight; a real `do`/`for`/`while` outer loop gets the weight but loop.c hoists the row's pointer, the row offset and
  the inner loop's already-hoisted array bases out to the function head. Neither matched.

The source change, and the measured result before and after (scores, the judge used, `fast_judge.py`):

- clean rewrite with a goto outer loop and a `do`/`while` inner loop: 2032; a block temp for the slot index
  (`{ u32 t = arg0 & 0xFF; index = t * 35; }`, the matched neighbour's idiom): 1803.
- `do {` opened before the index computation, `} while (0);` after the outer `goto`: 190 (phony outer loop; the
  allocation order became the target's, the texture cursor spilled).
- `count` as `s32` with `(u16)count == 8` / `(u16)count != 0`: 80 (no copy of the incremented counter).
- the cell's X load first in the X sum (`*(u16 *)(X + rec) + (col - 5) * size + ...`): 60.
- the fifth call argument `0x20` held in a local `w` assigned in each `if` arm: 45. With a literal in both calls loop.c
  matches the two constant sets (savings 2) and hoists them, so the stack argument is rematerialised through `$t1`;
  one set per arm of a user variable is set twice in the loop, so it is never a movable and stays `$v0`.
- the camera Z truncated into an `s32` local first (`zz = (s16)(s32)camZ; d = zz - D_8011AEA4;`): 0. Writing the
  `(s16)(s32)` inline, or into an `s16` local, put the eye and the stored value in swapped `$v0`/`$v1`.

Failed experiments that would otherwise be repeated:

- Every loop form for the outer loop (`do`, `for`, `while`, `for (;;) break`, `while (1) break`) with every inner form:
  2543-2950; loop.c hoists out of all of them. A `goto` straight into a real outer loop (multiple entry points) also
  stops the hoisting (680) but needs an artificial branch.
- Making the outer counter or the row pointer reuse another variable to win priority: far off (counts jump by 4-6
  refs per reuse).
- The saved best (337) relied on an out-of-bounds `u8 sp[0x10]` byte array with `sp + 0x1E` macros for the spilled
  cursor; the phony loop gets the same spill legitimately.

What is controlled evidence and what is one function:

One function, matched exactly in the app (`compile_and_diff`, matched best 0). The loop.c "phony" rule and the flow.c
weighting are read from the compiler source and visible in `passes.py --save` dumps (`.loop`: "is phony"; `.lreg`:
refs/live); the decomp-repair family `phony_loop_weight` emits the wrapper from the goto form.
