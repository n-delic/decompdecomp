---
title: a flag test joined to a loop condition differs from a break inside the loop (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 171-instruction N64 path-cursor setup, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target tests
`dist <= len` on entry, tests the found flag at the loop's head and repeats the float test at its foot, with
`found = 1` in the branch's delay slot.

`while (dist <= len) { if (found) { break; } ...; found = 1; }` is that shape. `while (dist <= len && !found)`
scored 1715 where the `break` form was exact (the app's judge). m2c drafts it as
`if (C) { loop: if (v == 0) { ...; v = 1; if (C) goto loop; } }`: rule `goto_once_flag_retest_while`
(decomp-repair #5156) rewrites that, 2602 -> 2460 on the saved best.

One function; the other steps to 0 were the outer loop rewritten over indexed records (on the repair list).
