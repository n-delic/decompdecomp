---
title: An s64 low-bit mask test is written on the low word: (s32)v & K (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 build 0001 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 47-instruction runtime helper of an N64
game that converts an `s64` to a `float` (libgcc's `__floatdisf` shape: negate, set a sticky bit when the value needs
more than 53 bits, convert the halves to double, add, negate, `cvt.s.d`). It sits right after the game's
`int64ToDouble` (the `__floatdidf` shape), which had already matched under the same build. The target tests the sticky
bits with one `andi $v0, $a3, 0x7ff` on the low word only.

The source change, and the measured result before and after (scores, the judge used), `fast_judge.py`:

1. A plain rewrite from the target, adapted from the neighbour's matched C, judged under the game's usual builds:
   0004 -O1/-O2 1715, 0006 -O2 1715 (the saved best had been tuned to 0004 -O1 at 1985). Under the neighbour's build,
   0001 -O1, the same source scored 815.
2. `if (value & 0x7FF) value |= 0x800;` with `value` an `s64` -> `if ((s32)value & 0x7FF) value |= 0x800;`: 815 -> 0.
   GCC 2.7.2 does not narrow a 64-bit AND that is only tested for zero: it builds the mask in two registers, ANDs both
   halves and branches on each (six extra rows). `(u32)value` is exact too.

Failed experiments that would otherwise be repeated: tuning the saved best under 0004 or 0006; 0001 at -O2 gives the
same 815 as -O1 before the cast, so the build was told by the neighbour, not by the level.

What is controlled evidence and what is one function: the cast was the only change between 815 and 0, on one
function. The build choice rests on the matched neighbour; the runtime's conversion helpers are a library of their own
in this game, so they are worth trying under the neighbour's build before the game's usual ones.
