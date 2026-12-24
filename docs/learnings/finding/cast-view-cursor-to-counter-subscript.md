---
title: a stepped m2c cursor with cast-view accesses back to a counter subscript (SN GCC 2.8.1 -O2)
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags: a 106-instruction N64 function filling a
seven-entry table of 16-byte records in a counted do-while, `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`. The draft stepped its own cursor (`p = TABLE; ... ((Rec *) p)->m = ..; p = (void *) (0x10 + (s32) old);`).
The only rows left were where the table's `lui`/`addiu` sits among the hoisted addresses before the loop.

The source change, and the measured result before and after (the app's judge): every access written
`((Rec *) TABLE)[i].m` and the cursor removed, 270 -> 0. loop.c then makes the cursor itself and sets it up after the
addresses it hoists. Library rule `cast_view_cursor_to_counter_subscript` (decomp-repair #5256).

Failed experiments that would otherwise be repeated: stepping the cursor plainly (`p += 4;`) with the saved-copy fence
removed scores 1575.

What is controlled evidence and what is one function: one function.
