---
title: A scan retried until it runs to its end is a `for` on the global bound, under the sibling SN 2.7.2 build at -O2 (240 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 41-instruction N64 menu-index picker: it steps an index down (wrapping to 7), scans a table of taken indexes for it,
and starts the scan again whenever it had to step. Its own profile was `sn-n64-272-0004 ... -O1`, and the saved best
(240 there) cached the bound and staged the scan's entry guard: `n = G; do { i = 0; c = n > 0; if (c) { do { ...;
i = i + 1; } while (i < G); } } while (i != n);`. The target loads the bound twice, once before the outer loop
(`lh $a3; ...; slt $t1, $zero, $a3`) and once after the guard inside it (`beqz $t1; ...; lh $a2`).

The source change, and the measured result before and after (scores, the judge used):

`do { for (i = 0; i < G; i++) { ... } } while (i != G);`, no local for the bound. Isolated judge, version 2 scores:

| C | 0004 -O1 | 0004 -O2 | 0006 -O1 | 0006 -O2 |
| --- | --- | --- | --- | --- |
| saved best | 240 | 535 | 240 | 320 |
| the `for`, reading the global everywhere | 120 | 215 | 120 | 0 |

The app's own trial was exact and applied the profile to this function only. Under 0006 `-O2`, from the best: the cached
bound alone written out 230, the guard alone unstaged 620, both 525, the `for` with the bound still cached for the outer
test 125.

Why, from the `.loop` dump: the `for`'s entry test is copied in front of the inner loop; loop.c first moves the inner
loop's read of G to its preheader (`$a2`, after the guard), then moves the entry test's read and `0 < G` out of the outer
loop, and the outer exit test's read matches the moved one (`done move-insn matches`), so both use `$a3`. Two loads of one
global, one before an outer loop with a kept `slt` and one behind the guard, are therefore the compiler's work.

decomp-repair rule `cached_bound_retry_scan_for` makes the whole edit as one child.

Failed experiments that would otherwise be repeated:

The library's greedy chain from the saved best under the right profile stopped at 220 (`counted_for_loop` does not take a
staged guard); from the plain form it went 620 -> 125 -> 0. The saved best scores better under the wrong profile (240)
than under the right one (320), so its score did not name the compiler: judge the plain loop form under both builds and
both levels. `sn-n64-272-0001`: 150 at `-O1`, 245 at `-O2`.

The mirrored picker (steps the index up, wrapping to 0; 45 instructions) from m2c's `goto` ladder:

Its best (915) was the `goto` ladder under `sn-n64-272-0004 -O1`, 1110 under 0006 `-O2`. The twin's source with the
step turned round is exact under 0006 `-O2` only; the wrong profiles again rank the ladder above it:

| C | 0004 -O1 | 0004 -O2 | 0006 -O1 | 0006 -O2 |
| --- | --- | --- | --- | --- |
| saved best (`int` counter, a search's `if (t >= 8) v = t = 0; else v = t;` clamp) | 915 | 1225 | 915 | 1110 |
| only the clamp plain, `v = arg0 + 1; if (v >= 8) v = 0;` | 1245 | 1615 | 740 | 680 |
| only the `for` with a `break`, counter left `int` | 2420 | 3190 | 2035 | 2170 |
| the `for`, counter `s16` | 1230 | 1435 | 490 | 485 |
| all three | 1395 | 1525 | 120 | 0 |

The ladder's shifted copies (`w = i << 0x10; ... w >> 0xF`) are a narrow counter, so the loop and the `s16` go in one edit:
decomp-repair rule `goto_retry_scan_for` (485 from the best, then `assignment_at_use` 0). Without it the greedy chain
stalled at 645.

What is controlled evidence and what is one function:

Two functions, twins of each other. The tables and the dump are controlled (one edit or one profile at a time).
