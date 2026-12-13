---
title: guard slot address half means void
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 15-instruction guarded table append in an N64 sports game: `if (n < 6) { p = base + n * 8; p->a = x; p->b = y;
p->c = z; count = n + 1; }`. The target's `beqz` to the exit has `lui $v0, %hi(base)` in its delay slot and the exit is a
bare `jr $ra`. m2c's draft was `u32` and ended `return count;`.

The source change, and the measured result before and after (scores, the judge used):

Saved best 20 (registers only: base in `$v1`, index in `$v0`). With `return count;` kept, `$v0` is live at the exit, so
reorg cannot put the base's `lui $v0` in the guard's slot. Declared `void` (no return): 30 alone. Then the address as
`base = D; off = n * 8; p = off + base;` (what `local_web_split` produces): 0, byte-identical in the app. A forward
branch slot that writes an address half into `$v0`, read next on the fall-through, proves `$v0` is dead at the exit.
decomp-repair `dead_v0_void_return` now offers `void` for that shape (decomp-repair #3202).

Failed experiments that would otherwise be repeated:

With the `u32` return kept, every spelling of the address (index first, base local, `&((s64 *)base)[n]`, `n << 3`,
fences) gave 20 or 60: either the registers or the slot fill was wrong, never both right.

What is controlled evidence and what is one function:

One function; the reorg reasoning (a live `$v0` at the exit blocks the slot fill) is a hypothesis read from the
outputs, since SN's cc1 has no public source.
