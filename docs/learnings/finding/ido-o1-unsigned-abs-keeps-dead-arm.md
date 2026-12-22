---
title: IDO -O1 keeps the dead arm of an ABS on an unsigned difference
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 171-instruction N64 clock-text drawer (frames to `m:ss`) sat at 870 through eight claims. The target has an
unconditional branch over code nothing reaches, with no compare before it:

    addu $t8, $t7, $at       # x + -C
    b    .L
    move $s0, $t8
    lw   $t9, 0x58($sp)      # unreachable: C - x
    lui  $t0, 0x4f
    ori  $t0, $t0, 0x1a00
    subu $s0, $t0, $t9
    .L:  sltu $at, $s0, $at

m2c can only write that as `if (0) { v = C - x; } else { v = x + -C; } if (v < K)`.

**Rule: a `b` over an unreachable arm at -O1 is a test that is always true by type, not a constant.** Here it is the
usual `ABS(x - C) < K` macro on a `u32`: `(x - C) >= 0` cannot fail, so the compare goes but both arms stay. The
result register `$s0` with a `move` into it is the ternary's value; the function has no `register` local.

| source | score |
| --- | --- |
| `if (0) { v = C - x; } else { v = x + -C; } if (v < K)` (saved best) | 870 |
| the same `if`/`else` on `x + -C >= 0U`, `v` compared after it | 720 |
| `(1 ? x - C : C - x) < K` (no local) | 1275 |
| `(x - C < 0 ? -(x - C) : x - C) < K` (no local) | 1347: the arms come out the other way round, with a second `b` |
| `(x - C >= 0 ? x - C : C - x) < K`, or `-(x - C)` in the second arm (no local) | 28, stack rows only |
| the same with one unread word local after the text buffer | 0 |

`x + 0xFFB0E600` and `x - 0x4F1A00U` give the same bytes, and so do `-(x - C)` and `C - x`. The polarity matters:
`>= 0` with the plain difference first.

**The last 28 points were the frame.** At -O1 an unread local still has a home, so the draft's leftover `u32 v;`, no
longer used, is what makes the frame the target's size. What the original declared there is not known. A
`register s32` for the text width instead took a second saved register (257).

The scores are the app's judge, in its standalone worker; the running app confirmed 0. The always-true test is
measured on this one function with the variants above; that cfe removes the compare without removing the arm is a
hypothesis (IDO is proprietary).

Repairs: decomp-repair rule `unsigned_distance_ternary` (870 -> 0 as one child, the local left declared). From C where
the unread local is already gone nothing reached 0: `ido_sp_frame_gaps` fills holes between and above the `spXX` homes, not
below them (requested on the repair list).
