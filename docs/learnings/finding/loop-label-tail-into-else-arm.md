---
title: a loop's shared labelled tail lives inside the last else arm that jumps to it
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 57-instruction N64 list walk. Two arms of an if/else each test a float and either share one action block or store
zero. The saved best had `continue; action: BODY` at the loop's end with `goto action` from both arms (m2c's shape).
gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g (the matched neighbours' profile).

The source change, and the measured result before and after (scores, the judge used):
The labelled block written inside the second arm, `if (B) { action: BODY } else { store }`, with the first arm's
`goto action` kept: 660 -> 0 (app judge-worker, saved with `suggest`). Decomp-repair rule
`loop_label_tail_into_last_else_arm` makes the change. Under the old profile without -g the saved best scored 1110.

Failed experiments that would otherwise be repeated:
The action block copied into both arms (no label) scored 40: the two copies gave the second parameter the higher
priority, swapping $s0 and $s1. The block inline in the first arm with `goto` from the second: 580. Early `continue`
for the store paths: 660. `prove_chain.py --families all` from the saved best stopped at 400.

What is controlled evidence and what is one function:
One function.
