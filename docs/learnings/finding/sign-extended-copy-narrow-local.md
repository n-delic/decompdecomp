---
title: A wide temporary's sign-extended copy is a narrow local, compared with the local first
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An N64 counter-wrap function (174 instructions, SN GCC 2.7.2 `-G0 -mips3 -O1`). The target computes the next index
as `lhu $v0; addiu $v0,1; addu $a1,$v0,$zero; sll/sra $v0` (raw sum kept in `$a1`, sign-extended copy in `$v0`),
then `lhu $v1,limit; slt $v1,$v1,$v0`, and reloads the start value into `$a1` when it is over. The saved best wrote it
with a shared wide temporary: `t = inline(c + 1); v = t; t = (s16)t; if (lim < t) v = start;`, and `t` was reused
later for a coordinate delta. Seven register rows (score 35): the sum landed in `$t0`, the temporary's later lives.

The source change, and the measured result before and after (scores, the judge used):

- `{ s16 n = c + 1; if (lim < n) n = start; v = n; }`: 35 -> 60. Registers now exact; only the limit's `lhu` is
  scheduled one slot before the `sll/sra` instead of after.
- The comparison mirrored, `if (n > lim)`: 60 -> 0 (app judge, `compile_and_diff`, matched).
- The library family `sign_extended_copy_local` (decomp-repair #2583) offers both from the saved best; its mirrored
  child judged 0, the plain one 60. `relational_operand_mirror` alone takes 60 -> 0.

Failed experiments that would otherwise be repeated:

Earlier agents tried s32/s16 copies of the sum, reusing other locals (`idxB` 65, `r` 90), splitting the temporary
after the branch (135), a separate `u16` limit (60) and a `__repair_inline` identity on the narrow local (60): none
gets the `$v0`/`$a1` pair without an `s16` local holding the sum. With the `s16` local, `n = c; n++;` scored 70 and
`v = n; if (lim < n) v = start;` 120: the narrow local must take the start value itself, then be copied.

What is controlled evidence and what is one function:

One function. The scheduling effect of the operand order (`n > lim` puts the limit's load after the sign extension)
is observed here only.
