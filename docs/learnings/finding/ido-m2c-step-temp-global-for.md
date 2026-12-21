---
title: m2c's step temporary over a global counter is a for loop on the global (IDO 5.3 -O1)
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:
An N64 scene-reset function of 207 instructions, built with ido-5.3 `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`. It has two loops counted by globals, which m2c writes as
`G = 0; do { ...; temp = G + 1; G = temp; } while (temp < 0xD);`.

The source change, and the measured result before and after (scores, the judge used):
`for (G = 0; G < 13; G++) { ... }` for both loops, with the two temporaries' declarations dropped
(isolated judge): 5306 -> 0, the match the app recorded. The loops alone score 4319 with the dead declarations
still in place (4219 without the lift's leftover fence label). The declarations take the frame slots, so they must go too.
`counted_do_while_step_for` now takes this spelling (RetroReversing/decomp-repair#4008), and `unused_scalar_local`
drops the temporaries.

Failed experiments that would otherwise be repeated:
None beyond the steps above. No library family before #4008 produced the for loop from this spelling
(`decomprepair propose` gave no child with it).

What is controlled evidence and what is one function:
This is one function; no controlled test.
