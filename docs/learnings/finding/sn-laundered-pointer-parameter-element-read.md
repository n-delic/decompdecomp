---
title: a pointer parameter typed narrow and cast back needs an element read with it (SN GCC 2.8.1)
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 display-list rectangle filler (70
instructions, `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) whose saved source declared the
first parameter `u16` and made the pointer with `do { p = (void *)(u16)x; } while (0);`. The one differing instruction
was an extra `andi $a0, $a0, 0xffff`.

The source change, and the measured result before and after (scores, the judge used): the app's judge. Parameter made
`void *p` alone: 100 -> 235 (seven register rows, two `lhu` in each other's registers). `*(u16 *)((u8 *)p + 2)` read as
`((u16 *)p)[1]` alone: 100, unchanged. Both: 0. The decomp-repair rule `laundered_pointer_parameter` makes both at once;
the family `field_struct_view_printed` also reaches 0 from the pointer-parameter source alone.

Failed experiments that would otherwise be repeated: `(u16)*(s16 *)((u8 *)p + 2)` (a cast, not an element read) stays
235, as does changing only the read at byte 0.

What is controlled evidence and what is one function: one function.
