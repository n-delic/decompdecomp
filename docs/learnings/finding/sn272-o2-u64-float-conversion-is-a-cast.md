---
title: A __cmpdi2 call feeding __floatdisf or twice __floatdisf of the halved value is a (f32)(u64) cast (SN GCC 2.7.2)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 200-instruction N64 timer-stop routine (it walks a table of 16-byte records `{f32 *out; s64 time;}`, indexed by
an `s16` counter against a `u32` count) built with `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`. Each
of its three `(f32)` conversions of a 64-bit time is expanded by the compiler into libgcc calls:
`__cmpdi2(v, 0)`, then `blez` to either `__floatdisf(v)` or `__floatdisf((v & 1) | (v >> 1))` doubled with
`add.s f,f,f`. The 64-bit constants 0 and 1 for the `and`s sit in two saved registers (`$s4 = 0`, `$s5 = 1`). A
`(u64) f * 64 / 3000` is `__fixunssfdi`, the halves shifted by 6 (`sll 6`, `srl 26`, `or`) and
`__udivdi3(hi, lo, 0, 3000)`. m2c writes all of this out as calls to the game's helpers (here `compareS64`,
`func_80021920`, `func_80021690`, `unsignedDiv64Quotient`), and a saved best tuned that way under 0004 `-O1`
reached 6095.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target with C casts: `now = (u64) osGetTime(); start = (u64) rec->time;` (`f32` locals),
`*out = (((u64) diff * 64) / 3000);`, the modes as a `switch`, the record as a typed array element and the
`1.2787724e-06f` float pool word as a literal. `fast_judge` and the app's `compiler_experiments` trial gave:
0006 `-O2` 0 (exact), 0004 `-O2` 60, either build at `-O1` 5275 (the libgcc calls are not inlined there, and the
link names `__cmpdi2` and `__floatdisf`, which the game doesn't define under those names).

Failed experiments that would otherwise be repeated:

Tuning m2c's call-by-call expansion (6095 under 0004 `-O1`, 7995 under 0006, 8155 at `-O2`): no spelling of the
helper calls is the compiler's own expansion. The hi/lo halves m2c passes as separate arguments are one 64-bit
value.

What is controlled evidence and what is one function:

One function. The shape (`__cmpdi2(v,0)` then `__floatdisf`/`2 * __floatdisf(v>>1 | v&1)`) is how GCC 2.7.2 expands an
unsigned 64-bit to float conversion when 64-bit compares are libcalls; the f64 form (`__floatdidf`) is the same
(docs/learnings/finding/libgcc-fixunssfdi-plain-source-sn0001.md). The repair that folds both is decompdecomp repair
request 1797888054-7a18 (f32 and the shifted `__udivdi3`) beside 1797887027-dc1b (f64).
