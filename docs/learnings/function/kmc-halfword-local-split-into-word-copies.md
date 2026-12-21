---
title: A halfword local m2c split into a word load, copy and narrow-back is one s16 local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
families: cast_reads_narrow, narrow_copy_web_s16_local
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's racer-slot callback (96 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`). It reads a word
field (`+0xC`), indexes a 0x2C8-byte record table by its low half, makes two calls and then indexes a second table by the
same low half. The target loads the field into `$v1`, copies it unextended to `$s0` (`addu $s0, $v1, $zero`), extends
`$v1` in place for the first index (`sll $v1, $v1, 16; sra $v1, $v1, 16`) and extends `$s0` again after the calls
(`sll $v0, $s0, 16; sra $s0, $v0, 16`). The Deep Permuter's best (20) was m2c's copy web: `t = *(s32 *)(p + 0xC); s = t;`,
`((s16) t) * 0x2C8`, and after the calls `s = (s16) t;`. An agent's later best (15) loaded `t` through a `volatile`
pointer, which kept the shape but read the extension from `$s0` (three register rows).

The source change, and the measured result before and after (scores, the judge used):

The local is `s16` and holds the load: `s16 s = *(s32 *)(p + 0xC);`, read as `s` for both indexes (no casts, no
temporary, no `volatile`). 15 -> 0 and 20 -> 0, the app's judge (byte-identical). A halfword local is held unextended in
its register: the copy into it is a plain move, and each read extends it, which is the target's second `sll/sra` of
`$s0` after the calls. With word locals the load and the extension are in one block, and combine either splits the load
into `lw` plus `lh 0xe` (an extra insn, the frame 8 bytes larger: 432) or cse reads the extension from the long-lived copy.

Failed experiments that would otherwise be repeated:

From the permuter's 20: `s32 s` -> `s16 s` alone 422, plus dropping the narrow-back 520; only all edits at once give 0.
Every non-volatile word-local order of the load, the copy and the index (six spellings) scores 432; the `volatile` load
written after the index 610.

What is controlled evidence and what is one function:

One function, with controlled steps. From the agent's 15 the library's `cast_reads_narrow` already finds the edit (one
child, 0); from the permuter's 20 none of 400 children improved, so the JSON rule `narrow_copy_web_s16_local`
(decomp-repair #4013) writes the whole web as one child, 20 -> 0. It needs a library pin to reach the app.
