---
title: IDO -O1, a returned division or remainder built in a $t register and then moved to $v0, is IDO 5.3
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Two leaves of an N64 game whose profile said IDO 7.1. A random-number step of 17 instructions ends
  `srl $v0; divu $zero,$v0,$at; mfhi $t9; or $v0,$t9,$zero; nop; jr $ra`; a volume scale of 33 instructions ends
  `bgez $v0; sra $t4,$v0,8; addiu $at,$v0,0xff; sra $t4,$at,8; or $v0,$t4,$zero; jr $ra`.
- The operand sits in `$v0`, the result in a `$t` register, and one move takes it to `$v0`.

The source change, and the measured result before and after (scores, the judge used):

| C, at `-g3 -O1 -mips1` | IDO 7.1 | IDO 5.3 |
|---|---|---|
| `seed = seed * 1103515245 + 12345; return (seed >> 16) % 0x50000;` | 205 | 0 |
| `return (v + 0x100) * scale / 256 * level / 256;` | 315 | 0 |

- Both were exact in an app `compiler_experiments` trial and applied to those functions only. No C change: 7.1 puts the
  last `mfhi` / `sra` straight into `$v0`.
- Five other leaves of the same game, matched at 7.1 with the same flags, are exact at 5.3 with the same C (isolated judge).
  So a match at 7.1 does not show that the file is 7.1; judge both before editing C.

Failed experiments that would otherwise be repeated:

- At 7.1, for the first: `s32`, `u32` and `u16` returns, casts of the result and `+ 0` all stayed at 205 (`s16` and `f32`
  returns were worse); a `register` local moved the operand to `$a0` and added a frame (320, 375).
- At 7.1, for the second: `s32`/`u32` returns, a cast, `+ 0` and `| 0` stayed at 315; a `register` result gave 125 at best.
  That 125 also was a local minimum: under 5.3 the `register` spellings are 125 and the plain return is 0.
- `-O2` at either compiler was far off (920 and 1470 or more).

What is controlled evidence and what is one function:

- Two functions, the same C and flags with only the compiler changed. Why 5.3 does it was not read from its source.

No new repair: from the saved bests or drafts under 5.3, decomp-repair `reload_temp_inline` (235 -> 0) and
`stored_global_readback` (960 -> 0) already reach the source. What was missing was the profile.
