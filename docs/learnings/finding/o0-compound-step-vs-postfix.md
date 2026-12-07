---
title: At -O0, `p += 1;` and `p++;` compile differently
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O0 -g; sn-n64-272-0001 -O0
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Two small N64 byte writers (a big-endian u16 and u32 written through a `u8 *` cursor, 28 and 43 instructions) with
unoptimised code (`$sp` copied into `$fp`), built with KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O0 -g` (SN64 2.7.2
`-O0` gives the same bytes). The target steps the cursor as `lw $v1,0xC($fp); addiu $v0,$v1,1; addu $v1,$v0,$zero;
sw $v1,0xC($fp)`.

The source change, and the measured result before and after (scores, the judge used):

m2c's `arg1 += 1;` adds into the variable's own register (`addiu $v1,$v1,1`, no copy): 440 (app judge, fast_judge
under the -O0 profile). `arg1++;` gives the fresh register and the copy back: 0. The `(u8)` casts on the stored
values make no difference. The low byte of a `u16` parameter is read as `lbu 1($fp)` from a plain `*p = v;` (m2c
drafted it as an uninitialised `unksp1` local). Decomp-repair family `o0_step_spelling` (PR 2814) offers both
spellings.

Failed experiments that would otherwise be repeated:

None; the function's own profile (SN64 `-O1`) scored 2430/3360 for any spelling.

What is controlled evidence and what is one function:

Controlled: the same source with only the step spelling changed, 440 vs 0, in one function; the second function
matched with the postfix spelling directly.
