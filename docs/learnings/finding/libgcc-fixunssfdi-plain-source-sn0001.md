---
title: libgcc __fixunssfdi is libgcc2.c's plain source under SN GCC 2.7.2 (0001) -O2
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 122-instruction float-to-u64 conversion in an N64 shooter's libgcc stretch (beside __cmpdi2, __floatdidf and
__divdi3 shapes): `cvt.d.s` of `$f12`, `a < 0` returns 0, a divide by the double 2^32 (0x41f00000_00000000),
`trunc.w.d` with the 2^31 correction, a call to __cmpdi2(v, 0) and then either __floatdidf(v) or
2 * __floatdidf((v >> 1) | (v & 1)), and finally an add or subtract of `(u32)` of the remainder. The calls and the halving
are GCC's own expansion of `(double)` of an unsigned 64-bit value when 64-bit compares are libcalls. It is libgcc2.c's
__fixunssfdi, built by SN GCC 2.7.2 (0001) `-G0 -mips3 -O2 -mgas -meb -mhard-float`, not the 0004/0006 build that the
sweep and the address range suggested.

The source change, and the measured result before and after (scores, the judge used):

The saved best (3015 under 0004 -O2) wrote out the compiler's expansion by hand: compareS64 and int64ToDouble calls,
the halving, and a float constant read through a pointer cast. libgcc2.c's source, verbatim, with the app's types:

    u64 f(f32 original_a) {
        f64 a = original_a; f64 b; u64 v;
        if (a < 0) return 0;
        b = (a / (((u64) 1) << 32));
        v = (u32) b; v <<= 32;
        a -= (f64) v;
        if (a < 0) v -= (u32) (-a); else v += (u32) a;
        return v;
    }

This source scored 2450 under 0004 -O2, 2610 under 0006 -O2, 3245 under 0004/0006 -O1, 3230 under KMC -mgp32 -O2,
1245 under 0001 -O1, and **0 under 0001 -O2**. The app's `compiler_experiments` trial confirmed it as exact, and `suggest`
applied it. The libcalls are __cmpdi2/__floatdidf in the object. The app's normal compile says they are "not a known
symbol" under the function's old profile, but the exact trial links them to the game's compareS64/int64ToDouble.

Failed experiments that would otherwise be repeated:

- Spelling out the u64-to-double expansion as calls (the m2c draft and the saved best): it never matches, and the m2c
  draft does not compile (it gives int64ToDouble two arguments).
- -O1 under 0001: the scheduler does not fill the prologue's `sw` slots or hoist the `lui 0x8000`.

What is controlled evidence and what is one function:

Verified by the app's judge on one function. The neighbouring __floatdisf and __floatdidf shapes matched under the same
SN 0001 compiler at -O1, so a libgcc stretch can mix levels: try 0001 at both -O1 and -O2 before any spelling.
