---
title: kmc shutdown guard passes tested global
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A shutdown routine of an N64 game: `v = 1; if (handle != 0) { v = hook(); handle = 0; }`, five zero stores,
`return v;`, with KMC GCC 2.7.2. The target loads the handle into `$a0`, tests it and calls with it still there.

The source change, measured with the app's judge: m2c's draft 380; `v = hook(handle);` (prototype `()`) 160;
with `-g` added as well 0. `-g` alone on the draft stays 380. The remaining 160 rows without `-g` were the
empty delay slot after `jr $ra` behind the stack release.

Failed experiments: making the function `void` and dropping `v` (410); `prove_chain.py --families all` under `-g`
(stopped at 265, no family passes the tested global).

Controlled: the scores above. One function: that the hook took the handle in the original. decomp-repair rule
`tested_global_passed_to_hook` offers the argument.
