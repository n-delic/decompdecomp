---
title: A gradient fill at -O1, 43215 -> 0 by register-allocation steps (conversion width, run order, bound fence, missing case labels)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu background (1173 instructions): a `switch` on a mode global picks start/end float colours and a
primitive colour, then one of two loops draws a vertical gradient one row at a time with `gDPSetFillColor`
(`GPACK_RGBA5551` of three blended float channels, every channel converted with `(u32)`, which GCC expands into the
compare-with-2^31 branch and an `or` of `0x80000000`) and `gDPFillRectangle`. The project's profile was `-O2`; the saved
best there was 43215. All 12 nearest matched neighbours were `-O1`, and an earlier `-O1` attempt (the brief's "closer
attempt under another compiler profile") was at 250 with only register rows left.

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py --toolchain gcc-2.7.2-kmc --replace-flags='-G0 -mips3 -mgp32 -mfp32 -O1'` (the app's
judge, isolated), the last confirmed by `suggest`, which saved the function as matched under that profile.

1. 250 -> 240: the primitive colour's `fr`, `fg`, `fb` had `$t2`/`$t4` exchanged. Every run `fb = 0xBE; fg = 0xBE;
   fr = 0xBE;` written `fr ...; fg ...; fb ...;` and every `fr = fg = fb = 0xFF;` written `fb = fg = fr = 0xFF;`, all
   eight arms together (one arm alone moved nothing). decomp-repair `constant_assignment_run_reverse`.
2. 240 -> 80: the green and blue channel locals had `$f6`/`$f4` where the target has `$f4`/`$f6` in both loops.
   `(u8)` instead of `(u32)` on the green conversion of the second `GPACK_RGBA5551` only: the same instructions (combine
   folds the zero-extension into the `& 0x7C0`), but the extension insn is there when flow.c counts live lengths.
   decomp-repair `unsigned_conversion_width`.
3. 80 -> 1: loop 1's hoisted `0x80000000` and the fill command's packet pointer had `$a1`/`$a3` exchanged (global.c
   priorities 0.2333 for the constant against 0.2222 for both others). `do { FILL(...); } while (0);` in loop 1 alone
   fixed them and exchanged the start x and the loop bound `h` (`$f14`/`$f12`, 220); fencing both `h = scale * K;`
   assignments as well gave 1. decomp-repair `loop_statement_bound_fence`.
4. 1 -> 0: no differing rows, only "Linked jump-table differences": the target's table sends 1, 3 and 4 to case 0's
   arm and 9 to case 8's. `case 1: case 3: case 4:` and `case 9:` added. decomp-repair `jump_table_missing_cases`
   (`linked_switch_labels` only exchanges existing labels and had no child).

With the four families, `prove_chain.py` from the 250 source reaches 0 by itself: 250 -> 90 -> 10 -> 1 -> 0.

Scaffolding the match keeps: four one-shot `do { } while (0);` fences (the earlier agent's around `x = 16.0f;` in the
first branch, the two `h = ...;` and loop 1's fill command), and the lone `(u8)` on one channel of one half.

Failed experiments that would otherwise be repeated:

- Declaration order of `r, g, b` and of `fr, fg, fb`: identical code (250).
- Blend spellings (`out = a; out -= ...`, the conditional expression, per channel, 81 combinations): no change; the
  copy-first forms change `g0`'s references and move the start colours instead.
- `do { } while (0)` around a whole blend or a blend arm: the inner "loop" gets loop.c's invariant motion (1375, 375).
- Pre-loop copies `r = r0; ...` and an initial `COLOR(r, g, b)` from them: deleted as dead, no change.
- Fill argument casts `(u16)` per argument, the packet increment written `(*gfx += 1) - 1`, `fr, fg, fb` as
  `u8`/`u16`/`s16`/`u32`: no change. A hill-climb over 30 single cast changes per command instance: no change past 80.
- `prove_chain --families all` (1185 children, `--combine 8`) at 250 and at 80: no improving child.

What is controlled evidence and what is one function:

One function. The flow.c/local-alloc.c/global.c reading (live lengths counted on RTL before combine; a constant set
once has its live length doubled; references weighted by loop depth; ties broken by allocno number) is from the
gcc-2.7.2 source; that each edit works through those counts is a hypothesis that fits the dumped `.lreg` numbers.
