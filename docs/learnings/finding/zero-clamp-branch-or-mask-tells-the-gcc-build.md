---
title: A clamp to zero is a branch from SN GCC 2.7.2 build 0006 and a nor/sra/and mask from 0004, 0001 and KMC
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An 18-instruction N64 leaf that steps a halfword global, subtracts a count less one, clamps the difference to zero and
stores two halfwords. The target clamps with a branch: `bgez $v1, L; sh $a0, ...; move $v1, $zero; L:`. The function's
profile was `sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

`int v = a - b; if (v < 0) { v = 0; } g = v; return a - v;` through `compile_snippet.py`, the same split at
`-G0 -mips3 -O1` for 0004 and 0006:

- `gcc-2.7.2-kmc`, `sn-n64-272-0001`, `sn-n64-272-0004`: no branch, `nor $v1, $zero, $v0; sra $v1, $v1, 0x1f;
  and $v0, $v0, $v1`;
- `sn-n64-272-0006`, `sn-n64-281`: a branch (`bltzl`) over the `move` of `$zero`.

So a lone `move $v1, $zero` under `bgez`/`bltz` on the same register, where plain C gives `nor; sra; and`, names the
compiler. Change the profile, not the C.

The source change, and the measured result before and after (scores, the judge used):

Saved best 440 under 0004 after 45 attempts. It avoided the mask by storing zero to the global inside the `if`, which
drops the store of a positive difference, so it was another program. Plain C, exact (0, the app's judge) under 0006 and
1000 under 0004:

    s32 v;
    s32 n;
    A = B + 1;
    v = A;
    n = count - 1;
    v -= n;
    if (v < 0) {
        v = 0;
    }
    C = v;
    A -= v;

The other half is the subtraction. Written in one expression, `A - (count - 1)` is folded to `A + 1 - count`
(`addiu $v0, $v0, 1`, 775). The bound in a local keeps `addiu $v0, $v0, -1` but is computed too early while the
difference is a fresh set (`v = A - n;`, 835). Copying the value into `v` first and subtracting from it is exact.

From m2c's draft the repair library gets there under 0006 by itself: 1490, `narrow_widening` 775,
`named_sum_difference` 0. The gap was the profile it searched under.

Failed experiments that would otherwise be repeated:

- Under 0004: the clamp as `if`, `?:`, two stores or a narrow local, at `-O1` and `-O2`: 1000 at best.
- Under 0006: `v -= count - 1;` without the local, 600; the bound as `s16`, 750; `n = count; n--;`, 665.
- Under 0006 from the saved best: `prove_chain.py --families all` stops at 320.

What is controlled evidence and what is one function:

The table of compilers is a controlled probe. The converse is not proven: a compiler that writes the mask may keep a
branch when the arm holds more than the one assignment, so a branch ranks 0006 first and does not rule the others out.
The spelling of the subtraction is one function.
