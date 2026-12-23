---
title: A final switch returning 0 per arm is branchless in the default; arms that break to one return keep the branch (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 101-instruction leaf: `switch (state)` with a jump table over 0..39, each arm updating a slot's float level and
integer gain, the default `if ((s32) state >= 0x28) return arg3; return 0;`. Compiler gcc-2.7.2-kmc
`-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the function's profile was applied through the app).

With `return 0;` in every arm and in the default, the default compiled branchless (`xori; negu; and`) and the arms
lost two `move $v0,$zero`. Writing every arm's `return 0` as `break`, the default's last one too, with one `return 0;`
after the switch gave the target's `slti; bnez; move` and the shared tail. App judge: 1395 -> 795 for the breaks
alone on the saved best; with a float local per arm (instead of one shared local) 0.

The shape is the library's rule `switch_zero_returns_break_tail` (decomp-repair #4831); `reload_temp_inline`,
`frame_copy_local_fold` and `local_web_split` finish from its child.

Failed: typed records and `-g` alone stayed at 680; a shared float local scored 20; an unused `long long` block
scored 70 and is scaffolding.

One function; the branchless default was confirmed on the app's judge in both directions.
