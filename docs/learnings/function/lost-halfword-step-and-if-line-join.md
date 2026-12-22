---
title: a lost u16 step, and a constant default on the line of its if (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 97-instruction N64 update routine: two calls, a float blend, a float-to-u32 accumulate, under
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The saved best scored 1170 without `-g` and 400 with it.

It lacked a whole statement, `p->phase -= 0x11C6;` on a u16 member: the target's `lhu; addiu -0x11C6; sh`,
interleaved by sched2 with the float statement before it, had no C at all. Restoring it: 400 to 100. The last
row (an extra `nop` after `c.lt.s`) was the source line layout of `target = 4350.0f;` followed by
`if (x > 0.0f) { target = 6666.0f; }`: written `target = 4350.0f; if (x > 0.0f) {` on one line, or as
`x > 0.0f ? 6666.0f : 4350.0f` assigned to the local (library `guarded_constant_ternary`): 0.

Failed: `switch` with `case 0: case 1:` for the `>= 0 && < 2` test (nested `if`s are what the target does);
the `?:` written inside the blend expression (the constants fold into the product).

These are measurements of one function; the line layout result agrees with the earlier `-g` line-note entries.
