---
title: a masked flags global's signedness decides whether gcc 2.7 duplicates a while test before or after loop.c hoists
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 184-instruction N64 scene main loop (SN GCC 2.7.2 `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`):
`while (!(F & 7) || (F & 8) || ((F & 1) && progress < 0.99f)) { ...calls and display-list writes... }` with `F` a
halfword global the target loads with `lhu`. The target hoists eight invariants (address highs, `0x06000000`, three
table addresses) into `$s0-$s7` before the first test (frame 0x40), tests the flags at the top, and repeats only the
flag tests at the bottom, which branch back into the top's float test (m2c calls the flowgraph irreducible).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge-worker (fast_judge.py) and confirmed by a `compiler_experiments` trial (EXACT), applied.
- m2c goto draft (saved best, tuned under 0004): 6668 under 0006.
- Plain `while` rewrite with the callees' real prototypes, `extern u16 F;`: 5468 (frame 0x30, four hoists, the
  top copy merged into the bottom test by cross-jumping).
- `if (cond) do { } while (cond);`: 3125. `for (;;) { if (cond) {} else break; ... }`: 1835 (all hoists right,
  but the bottom is `j top`, not the target's test copy).
- The same `while` with `extern s16 F;` and nothing else changed: **0**.

Why, from the gcc 2.7.2 source and the `-d` dumps: `expand_end_loop` (stmt.c) rotates the flag part of the exit test
to the loop bottom (it stops at the float compare's label), and jump.c `duplicate_loop_exit_test` copies an exit test
of at most 20 RTL insns before the loop. With `u16` the rotated test is 19 insns, so the first jump pass copies it
(`NOTE_INSN_LOOP_VTOP` already in `.jump`); the copy branches into the body, and loop.c hoists almost nothing. With
`s16` the masked tests carry extra extension insns (22), so jump1 leaves the loop entered at the bottom, loop.c hoists
every invariant in front of it, and the jump pass that `-frerun-cse-after-loop` runs after loop (after_regscan = 1)
copies the now shorter test (VTOP first in `.cse2`). Since `F & 7` loads with `lhu` either way, the type never shows
in the loads: only in the loop's shape and the hoisting.

Failed experiments that would otherwise be repeated:

Respelling the condition (`== 0` / `!= 0`, casts to `s32`, extra parentheses, `(f32)0.99`) left it at 5468; the
float constant as an extern instead of `0.99f` was worse (8098); `s32 F` was 5858. Under 0004 the exact source is
1670, so the function's profile was the other thing to change.

What is controlled evidence and what is one function:

One function. The mechanism (the 20-insn limit and the second `duplicate_loop_exit_test` after loop) is read from the
compiler source and confirmed in this function's dumps; the lesson that generalises: when a `while` loop's hoisting
or test copy is wrong and spelling doesn't move it, flip the signedness of the narrow globals its test reads (the
test's RTL size, not its assembly, decides). Repair request 1797888568-db31 asks `global_scalar_type` to offer that
same-width flip.
