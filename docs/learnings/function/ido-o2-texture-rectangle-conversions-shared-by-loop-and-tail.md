---
title: A texture-rectangle drawer whose conversions are u16 locals shared by the row loop and its tail
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 773-instruction N64 function that draws a
texture in rows that fit texture memory: a counted loop of eleven display-list packets a row (load tile, a
`gSPDisplayList` whose address is a call's result, a scaled texture rectangle), then the same packets for the rows left
over. The project builds at `-O1 -mips1`; the target is `-O2 -mips2` (`beql`, filled delay slots). Each float to integer
conversion is the unsigned one, about 25 instructions (`cfc1; ctc1; cvt.w.s; cfc1; andi 0x78`, 2^31 in `lui $at, 0x4F00`).
The saved best was an 81-instruction stub at 75117, and the app's draft did not compile.

The source change, and the measured result before and after (scores, the isolated judge, then the app: 0): written once
from the target with the SDK's macro shapes on a `gfx++` cursor, 29739 at the first compile, then

| edit | score |
| --- | --- |
| the converted values `(u16)`, not `(u32)`: the target copies each result (`or $t7, $t6, $zero`) before it uses it | 27630 |
| five `u16` locals declared above the tile height, which puts it at its frame offset | 27266 |
| `dsdx`, `dtdy`, `w * sx`, `h * sy` and `w * h` set before the loop and read in the loop and in the tail | 4437 |
| the tail's `(u16) (rem * sy)`, used after the call, in a `u16` local set at the tail's top | 2595 |
| `i * size + (u16 *) img` for `(u16 *) img + i * size` | 700 |
| `if (rem)` for `if (rem != 0)` on a `u16` | 0 |

The third row is the lesson. The target computes all of it again after the loop, and computes it under the loop's guard,
so nothing in it shows a local. The order of the preheader does: with the values written in place uopt hoists them in the
order the body first computes them; the target had `dsdx`, `dtdy`, the width, the height and `w * h`, an order no body gives.

Failed experiments that would otherwise be repeated: the same locals set inside the loop, first in the body (29270: uopt
reads through them, and the order stays the body's); set before the loop but read only in the loop (25716); the row's y
computed later in the body (28031 to 30281); four orders of the assignments (4437 or 4467, but the one with the height
first exchanges `$f0` and `$f2`, 30 at the end); the product set before the loop alone (28197 from 26631: it pays off only
with the width and height).

What is controlled evidence and what is one function: from the match with every conversion written back in place (26991),
decomp-repair's `loop_shared_conversion_local` and `loop_shared_quotient_pair_locals` reach 0 again in four steps, in either
order; `block_conversion_local_before_call` (2706 -> 700) and `unequal_product_operand_first` (5 -> 0) undo one edit each. All
three `m2c_*` rules of that pull request (#4600) were judged on m2c's draft of this function: 77845 -> 50293. m2c drops the
sign of these conversions (`(s32)`), spells the integer to float ladder out (`if ((s32) x < 0) { v += 4294967296.0f; }`)
and reads a stale `$at` as `2.1474836e9f` where the target divides 1024.0. The hoisting order is one function's.
