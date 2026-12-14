---
title: m2c skipped parameter slot
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 40-instruction loop in an N64 bowling game (SN 2.8.1, the flags above) that walks a 3-entry word table in a
record, calls two functions when an entry equals a key, then calls a function pointer from a second table. The
target copies `$a2` into `$s4` in the prologue and never reads `$a1`. m2c declared the function
`(void *arg0, s32 arg2)`: it named the parameter by its register but left out the unused `arg1`, so the
compiler took the key from `$a1`.

The source change, and the measured result before and after (scores, the judge used):

`s32 f(void *arg0, s32 arg2)` became `s32 f(void *arg0, s32 arg1, s32 arg2)`; nothing else changed.
fast_judge 5 -> 0, and the app's judge recorded the match. `signatures.py` names it at setup
("[own-prototype] ... reads $a2 before writing it: it takes at least 3"). The `m2c_refinement` family already
makes this child (`prove_chain --families m2c_refinement` scores it 0 from the saved best), but the app ranked it
first while generating it last, after the session's goal could fill, so local repair trials never tried it
(fixed in decompdecomp #6585).

Failed experiments that would otherwise be repeated:

None needed. Earlier agents' 70 attempts reworked the loop's spelling (pointer walks, loop-weight wrappers) from a
KMC draft; the score never fell below 5 until the parameter list was fixed.

What is controlled evidence and what is one function:

One function. The rule is general: an `argN` name with a gap before it in an m2c prototype means the skipped
slots are parameters the function ignores.
