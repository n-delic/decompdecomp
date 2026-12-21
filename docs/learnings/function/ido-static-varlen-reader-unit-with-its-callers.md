---
title: IDO -O3 static reader matched in one unit with the library functions that call it
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 19-instruction reader of a variable-length MIDI number in an N64 game that links SGI's library: `lbu` through a
pointer in the struct, a test of `0x80`, and a loop that shifts by 7 and adds `andi 0x7f`. The loop's two `andi` use
`$t6/$t7` again after `$t8/$t9`; the function compiled alone goes on to `$t0/$t1`. It is a `static` helper of a file
built at `-O3`, and its only two callers are recognised library functions whose C is published. Exact with
`ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, for this function only.

The source change, and the measured result before and after (scores, the judge used):

- Saved best, compiled alone with `ido-7.1 -O2`: 15 (three register rows: the byte in `$t5`, not `$v0`).
- The same body, unchanged, made `static` in one source with its two real callers, at `-O3`: **0** (fast_judge.py, then
  the app's own judge). The clean body (`c = *p->cur++; value = c; if (c & 0x80) ...`, one `s32` byte variable) scores
  20 alone and **0** in the unit, and is the C that was kept.
- The app takes such a source only when every body in it is exact (`app/compiler_context.py`). The entry is exact in the
  unit under both compilers, but one caller is 25 off under `ido-7.1` and 0 under `ido-5.3`, so `ido-7.1` was refused
  and `ido-5.3` accepted. When a unit's entry is 0 and it is still refused, try the other IDO before changing C.

Failed experiments that would otherwise be repeated:

- The function alone: 48 spellings of the byte, the value and the loop: 20 at best. Other levels: `-O0` 4410, `-O1`
  4375, `-O3` 15 to 20; `-g3` 175 to 180.
- The unit at `-O2` instead of `-O3`, both compilers: 20. The callers matter only through `-O3`'s allocation across
  functions.
- A unit around the plain m2c body stays at 285 and around a near-clean one at 25: the unit fixes the registers, not
  a wrong body.

What is controlled evidence and what is one function:

One function, matched. The rule behind it is `finding/ido-o3-ipra-static-leaf-regalloc.md`. The repair
`static_helper_caller_unit` (decomp-repair) builds the unit and `app/library_units.py` runs it in the profile probe: on a copy of the
project with the function reopened at 15, the probe found and applied this match by itself in 7 compiles.
