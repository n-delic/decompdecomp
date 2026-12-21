---
title: A nested grid loop whose draft carries `row * width` round the inner loop is a plain nested `for`
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: two 25 and 27-instruction N64 leaves that walk
13 rows of `width` 8-byte cells, under `sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2`. The target has `mult $a2,$v1` before
the inner loop and again just before its `bnez` (whose slot is a `nop`), and the `mflo` inside the body. m2c reads that
as a local: `n = p->width; x = 0; if (n != 0) { k = y * n; do { ... k ...; n2 = p->width; x += 1; k = y * n2; } while (x < n2); }`.

The source change, and the measured result before and after (scores, the judge used): writing the inner loop as
`for (x = 0; x < p->width; x++) { ... (y * p->width) ... }` and nothing else took the raw drafts from 330 and 515 to 0 in
the isolated judge (decomp-repair rule `rotated_row_product_for`). The app recorded both matched with a typed version of
the same loop, `(p->cells + x)[y * p->width].field`, which also matched the eight other copies in the game.

Failed experiments that would otherwise be repeated: 400 judged children of the existing repair families improved
neither draft (the runs stopped at their cap, with about half the children unjudged).

Two neighbouring cases under the same compiler. A 36-instruction constructor stuck at 210, with the last call's
`li $a1` placed after the arithmetic instead of before it, was the same through sixteen spellings of the last block. The
cause was the function's first call: passing the untouched second parameter on, `init(p, arg1)` instead of `init(p)`, gave 0
(`argument_passthrough_to_callees`). And an 82-instruction loader read one symbol's address off another's register
(`addiu $a0,$s0,-0xd50`). Naming it as its own symbol scored 485, and writing it as an offset from the symbol already in the
register, `B - 0x9A8`, scored 0.

What is controlled evidence and what is one function: the scores are these functions only. That the second `mult` comes
from filling the branch's delay slot is a hypothesis; no compiler dump was read.
