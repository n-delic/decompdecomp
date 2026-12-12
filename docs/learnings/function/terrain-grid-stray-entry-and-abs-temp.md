---
title: A terrain-grid builder: five stray words before the entry, then a typed rewrite (20471 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's terrain-grid builder (559 instructions, SN64 GCC 2.7.2 `-G0 -mips3 -O2 -mgas -meb -mhard-float`): it
takes the camera's grid cell, clamps a 48 x 48 window, and for every cell in front of the camera (a rotated depth test
and a side test against `depth * 1.2`) writes a quad record, links it into a per-texture bucket list and fills each of
its four corner vertices once per frame (a stamp field), with a normal from the height map normalised by `sqrtf`.

The split had given it five extra words in front (`lui/lw` of a global, `lw 0x10($a2)`, a `bgez` and its slot) and an
agent history of "start boundary, awaiting review" notes over 90 hours at a saved best of 18472. They are stray: the
`bgez` lands on the `lwc1` half of the next `lui $at`/`lwc1` pair (an assembler macro: no compiler branches into it),
the values they load are never read, nothing calls or points at the first word, and the previous function returns
just before them. The real entry's prologue starts with the `sin` argument's `lui $at; lwc1 $f12` *above*
`addiu $sp` (sched2 moves it past the RTL prologue, which has no blockage), and typed C reproduced exactly that. The
boundary was fixed with `decomp boundary SLUG FUNC trim_start --end 0x...` (the body is now its own function).

The source change, and the measured result before and after (scores, the judge used):

Scored on the trimmed extent (the app's judge on a function row cut at the real entry, then the app itself):

| step | score |
| --- | --: |
| clean typed rewrite from the assembly (records for vertex, quad and bucket; float literals) | 20471 |
| the second row's vertex index `vj` (stepped beside `vi`) dropped for `vi + width` (loop.c's own giv) | 9090 |
| every record access indexed directly (`Q[n].f`, no `q = &Q[n]` local: idx+base `addu` order), declarations in spill-slot order | 7765 |
| the vertex's `y` stored *before* its stamp, so the stamp store makes cse drop the stored `y` and the target's `lh` read-back appears | 4955 |
| the height-map index `x + z * 128` written inline (a giv), not a local | 3855 |
| corners 2-4's height reads indexed directly with the offset folded (`H[i + 129]`): idx+base and folded offsets | 1050 |
| one float for the normal's length, `f64` for the depth (one `cvt.d.s` reused for `> 0.0` and `* 1.2`) | 915 |
| the side value and the length one local, and the abs written `d = t; if (!(t > 0.0)) { d = -t; }` | 0 |

The last row is two edits that are each no better alone (merge: 910, arm order: 915). `float_local_merge` and
`else_single_arm_swap` make the halves, but a greedy chain from 915 took the merge that scores best alone (the side
value with the first normal's `nx`: 20, then 15) and stopped. Only the merge with the local that becomes `sqrtf`'s
argument pairs with the swap; decomp-repair `float_abs_merged_arm_swap` offers the two as one child.

Failed experiments that would otherwise be repeated:

- KMC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the compiler map's suggestion for this stretch): 17990 where SN 0001 gave
  7765 on the same C; `sn-n64-272-0004`/`-0006`: 28304 / 36578.
- The abs as a ternary, as `if (side > 0.0) {..} else {..}`, `if (0.0 < side)`, or with the copy first: all 915 with a
  separate side local; `if (side <= 0.0)` is a `c.le.d` (1115).
- `volatile` heights, a `short *` to the field and a `y` field type change do not stop cse forwarding the stored `y`;
  only a store between the `y` store and its read does.

What is controlled evidence and what is one function:

One function. The `y`-before-stamp read-back reproduces in a 3-line snippet under the same compiler (controlled); the
`$f2`/`$f12` explanation of the last step is a hypothesis from the diff.
