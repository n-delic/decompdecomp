---
title: A nested state if-ladder left at 1830 is a three-case switch built with -g
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 routine of 165 instructions that
dispatches on an `s16` state (0, 1, 2); KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The saved draft had the
dispatch as nested `if`s under the project's default profile (no `-g`).

The source change, and the measured result before and after (scores, the judge used): the draft scored 1830 under the
default and 1370 under `-g`. A plain `switch` with the arms in target order scored 0 (the app's judge, applied to this
function only). `prove_chain.py --families all` from the saved draft under `-g` reaches 0 in one step with the library's
`embedded_if_tree_switch`, so no new repair is needed.

Failed experiments that would otherwise be repeated: writing the last two calls of the first arm as `if`/`else` (350):
the target calls the second one on both paths, and its jump into the other arm's tail call is cross-jumping.

What is controlled evidence and what is one function: one function; the gap was the profile, not the library.
