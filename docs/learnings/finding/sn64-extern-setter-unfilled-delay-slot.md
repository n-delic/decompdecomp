---
title: sn64 extern setter unfilled delay slot
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -O2 -mgas -mcpu=VR4300
evidence: observation
date: 2026-12-19
---

What the function (or case) looked like and the exact compiler and flags: one-store and one-load accessors on a fixed
RAM address in an N64 game (`lui $v0, hi; sw $a0, lo($v0); jr $ra; nop`, or `lui $v0; jr $ra; sb $a0, lo($v0)`),
built with `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

The source change, and the measured result before and after (scores, the judge used): the machine draft wrote the
address as a cast, `*(s32 *)0x40080270 = arg0;`, which this compiler builds through `$at` (`lui $at; sw $a0, lo($at)`)
and never matches. Written as `extern s32 D_40080270; D_40080270 = arg0;` it uses a real register for the high half.
Six accessors of 3 to 6 instructions then judged exact (the app's own `_judge_with`, linked at the real address): four
at plain `-O2`, two (setters whose store sits before the `jr`, a `nop` after it) only with `-fno-delayed-branch`.

Failed experiments that would otherwise be repeated: ten C spellings (local pointer, struct field, array index,
`volatile`, `u32` arithmetic) with KMC GCC 2.7.2 over seven flag sets, and IDO 5.3 and 7.1 at -O1/-O2, never gave the
`$v0`/`$v1` base: KMC uses `$at` for stores, IDO uses `$t6`. KMC with `-g` gives the unfilled slot but still `$at`.

What is controlled evidence and what is one function: six functions of one game, judged exact; the `$at` against real
register difference was reproduced on tiny test files, so it holds for the compiler, not only this game.
