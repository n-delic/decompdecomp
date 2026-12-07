---
title: A grid-visibility loop at -O1: spill-slot struct members as locals, loop.c's shrinking threshold, a callee's s32 return
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 511-instruction N64 display-list function: a fixed run of RDP commands, then two nested `do { } while` loops over a
grid (outer counter `i`, inner `j`, both `u16`-masked) that fill nine `s32[3]` points on the stack, call a
visibility test on each, and call a grid builder when one is visible (or when two range tests on the player's grid
cell pass), then two matrix pushes. The function's profile was KMC 2.7.2 `-O2`, where the best stalled at 1185; the
brief's "closer attempt" was SN 2.7.2 as0004 `-G0 -mips3 -O1 -mgas -meb -mhard-float` at 585, which is the profile
that matched.

The target's frame has a run of 8-byte slots at 0xC0..0x110 holding a byte at +7, a halfword at +6 or a word at +4:
under `-mips3` reload spills a pseudo into a `word_mode` (8-byte) slot and keeps the value at the big-endian tail,
so these are spilled locals (four visibility bytes, the two grid coordinates, a flag, two loop invariants), read
back through the spill register (`lhu $t0, 0xe6($sp); sll $v0, $t0, 16`, `lw $t0, 0x104($sp); and $v0, $t0, $v0`).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py --toolchain sn-n64-272-0001-as0004 --replace-flags=...` (the app's judge), from the 585 source:

| step | alone | combined |
| :-- | --: | --: |
| E1 drop `volatile` from the frame struct's `p10[3]` (reorg would not fill a branch slot with the volatile store) | 225 | 225 |
| E2 the struct's tail members (`u8 padC[7], c7; ... volatile u16 e6; ... s32 fc;`) as plain locals, declared in member order (slot order is regno order) | 4811 | 4451 |
| E3 the flag `fc = (s16) gx < 13;` set before the loops written at its one use inside them | 1350 | 3908 |
| E5 the outer pass's values (`t = i & 0xFFFF; x = t << 5; x + 0x80; x + 0x40`) computed at the top of the inner loop, and `(t < 0x11U) & (j >= 0x18U)` staged as `c1 = t < 0x11U;` there, used as `c1 && (j >= 0x18U)` | 585 | 50 (E1+E2+E3+E5) |
| E7 `isPointOnScreen` declared `s32 isPointOnScreen();` (its matched C returns `s32`) instead of m2c's `u8` | 585 | 0 |

Why E3/E5 are needed: as struct members the coordinates were memory, so nothing that read them was loop-invariant;
as pseudos, loop.c hoists every compare of them unless its `threshold` has already dropped. loop.c moves a movable
only when `threshold * savings * lifetime >= insn_count`, `threshold = (calls ? 1 : 2) * (1 + n_non_fixed_regs)`,
and every move lowers `threshold` by 3 (`move_movables`). The target moved `t`, `x`, `x + 0x80`, `x + 0x40`, `t < 17`
(user variable, long life) and `t == 32`, then refused the coordinate compares (life 2, savings 2); the `-dL` dump
("savings 2 not desirable", "cond forces ... not safe") shows the same once the outer values are recomputed in the
inner loop and the flag is inline. The `t == 32` compare had to stay m2c's `(t == 0x20) & (j == 0x18)`: a staged
`c2` changed sched1's order of the two hoisted compares (`(c2 != 0) & ...` 270, inline 50).

E7 is a register-priority change only (50 -> 0, ten rows): with `u8` the callee's result is truncated in RTL and the
three saved-register results tie below the loop invariants in global.c; `s32` (the callee's real return) gave the
target's `$s3`/`$s5`/`$s6`. signatures.py reported it at claim time ("[return-type] ... Declare `s32`"), but
decomp-repair `matched_prototype_repairs` skipped the unprototyped `u8 isPointOnScreen();`.

Failed experiments that would otherwise be repeated:

- Goto loops (no loop notes) put the spill slots right but lose the target's two hoisted compares (3434).
- Spill locals with both loops real and the outer values left in the outer body: loop.c hoists the coordinate
  compares out of the inner loop (4842-7108).
- `u16 dx = gx - 37;` to stop the coordinate chain moving works but is not needed once E5 lowers the threshold.
- Respelling where `x`, `x + 0x80`, `x + 0x40` and the compares sit before the inner loop: 24 placements compiled
  identically (270) while `isPointOnScreen` was `u8`.
- Every decomp-repair family run on the 585 source (`propose` plus each registry module with the target's asm):
  none below 585.

What is controlled evidence and what is one function:

Family check (decomp-repair branch build, `decomprepair run frame_spill_struct_locals` on the 585 source, each child
judged): volatile dropped 1005, members as locals 4451, flag inlined 3908, reseated with `c1` staged 50 (with `c2`
also staged 2088); that 50 child with the prototype `int isPointOnScreen();` that `matched_prototype_repairs` now
proposes is 0. `matched_prototype_repairs` still declines a source that keeps m2c's `#ifndef M2C_DEFINES` prelude or
`#define` lines in the function body (its `view` and `#if` guards), as this one did: a remaining gap.

One function. The spill-slot reading (8-byte slots, value at the tail under `-mips3`) and the loop.c threshold rule
are read from the compiler source and this function's dumps; the step scores are measured. decomp-repair
`frame_spill_struct_locals` emits E1, E1+E2, E1+E2+E3 and the E5 children cumulatively; `matched_prototype_repairs`
now also fixes the return type of an unprototyped `T f();` from the callee's matched definition (E7).
