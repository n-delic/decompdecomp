---
title: SN GCC allocates separate switch-case snapshots
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

Two cases in an N64 switch snapshot the same word before their respective
loops. The saved source uses one signed local for both snapshots. In the
exact source, the first case stores its snapshot in a block-local signed
word. The second case keeps its original local. Both cases keep the read
before their loops. The app verified a linked score of 0 from 35 under
the same profile.

The exact source also corrected a helper prototype to use its defined
signed parameter type. In an isolated linked replay, applying only that
prototype correction scored 35. Isolating the case-local snapshot scored
0 with either prototype. The existing Rust `case_temporary_split` family
also produced exact source variants with the new local declared at function
scope. Splitting just the first case and splitting both cases independently
each scored 0. Separating the source lifetimes was sufficient in this case.
