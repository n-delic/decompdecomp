---
title: a state machine whose member updates went through locals, exact with -g and in-place updates
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 220-instruction part-animation state machine (two `switch`es on a `u16` state, float members stepped and clamped),
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, saved best 4125.

`-g` was needed (tell: `nop` in front of `mul.s`, empty delay slots): the same typed rewrite scored 3520 without it,
1190 with it. Then `default: return;` in the first switch, `case 1: return;` in the second, and members updated in place
(`s->vel *= K; if (s->vel < L) ...`, `s->t -= K;`, `if (++s->counter >= N)`) gave 0. From the saved best with `-g` (2200)
the library's chain stopped at 1145-1455: it had no form of the in-place updates, now rule
`member_staged_temp_in_place` (880 -> 320 with the clamps, 500 with the stepped member, 0 with both).

A matched sibling with the same state layout was the best start for the rewrite.
