---
title: Byte compare loop written as parameters indexed by the counter (IDO 30 -> 0)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 22-instruction `memcmp`-style function in an N64 game (IDO 7.1, the profile above; IDO 5.3 scores the same):
`beqz $a2` guard with `move $v0,$zero` in its slot, then `move $v1,$a0; move $a3,$a1`, a loop loading `lbu $a0,($v1)`
and `lbu $a1,($a3)`, `sltu` against the count before `beq`, and the two pointer steps in delay slots.

The source change, and the measured result before and after (scores, the judge used):

The saved best (30) walked m2c's copies `p = arg0; q = arg1;` with `p++; q++;` beside `i++`. The match indexes the
parameters by the counter, reads them in the conditions directly, and steps the counter at the exit test:

    if (arg2 != 0) {
        i = 0;
        for (;;) { if (arg0[i] != arg1[i]) { if (arg0[i] < arg1[i]) return -1; return 1; } if (++i >= arg2) break; }
    }

The two `move`s are IDO's own strength-reduced induction pointers, so no copy of a user pointer can give their
registers and order. Measured with the app's judge (fast_judge): cursors and `c`/`d` temporaries 130 (IDO coalesces
`q` into `$a1`); same with `p` fenced in `do { } while (0)` 30 (q gets `$a0`); `arg1` stepped directly 15 (its split copy
is emitted before `i = 0`); index form with `c = arg0[i]; d = arg1[i];` temporaries 140; index form, reads inline, `i++`
before the exit test: 0. decomp-repair `param_cursor_counter_index` proposes the index form with and without the
temporaries inlined.

Failed experiments that would otherwise be repeated:

- `for (i = 0; i < n; i++)` and `while (i < n)` loops: IDO unrolls them by 4 (5600-6400), also with `-Wo,-loopunroll,0`.
- Declaration order of the locals, `void *`/`s32` parameter types, `s32`/`u32` temporaries, a 48-way grid of the three
  initialisations' order and fences: 30 at best.
- `-O3`, `-O1`, IDO 5.3: no better.

What is controlled evidence and what is one function:

One function; each score above is the app judge's. The rule "a loop whose pointer copies IDO keeps in fresh registers
may be indexing the parameters" is a hypothesis for other IDO loops.
