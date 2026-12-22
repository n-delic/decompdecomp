---
title: A shared arm tail written once, and a counter stepped before a float product (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 racing game's 226-instruction effect state machine (a `switch` over a state byte). Under the project
default the saved best scored 880; the same source under `-g`, the profile 8 of its matched neighbours use, scored 140.

The source change, judged by the app's judge: (1) a byte counter step that ended both arms of an `if`/`else` written
once after it (the target tests it with `andi 0xff`, not a reload); (2) in another arm, the counter step put before the
`x = x * 0.75f;` product, so the test reloads the counter (`sb; lbu`) after the float store. Each alone is worse
(200 and 220 against 140); together 0. decomp-repair rule `arm_tail_hoist_counter_before_product` offers both.

Failed: the families of `prove_chain.py --families all` under `-g` (400 variants) found nothing. `common_arm_tail_hoist`
skips an `if` that follows a `case` label.

Controlled: both single edits and the pair were judged. One function.
