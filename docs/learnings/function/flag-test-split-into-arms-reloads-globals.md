---
title: flag test split into arms reloads globals
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 123-instruction N64 menu handler, KMC GCC
2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (its profile had no `-g`). The target tests a flag with `bnel; li $s0, 1` once,
then loads a global again (`lui; lw`) in both arms of the following `if`, although nothing between stores to it.

The source change, and the measured result before and after (scores, the judge used): from `p = f() & M; if (c == 0)
{ p = b & M; } if (p) { flag = 1; }` (1515, `fast_judge.py`) to `if (c == 0) { if (b & M) { flag = p = 1; } } else if
(p) { flag = 1; }` (decomp-repair `override_flag_test_into_arms`). Two arms reaching the join make cse read the global
again; jump2 cross-jumps the two tails back into one. The chained `p = 1` (never read) stops jump1 from turning the
first arm's `flag = 1` into `sltu`, which it does because `flag = 0` is visible back to the function's start with no
label between. With `address_temporary` and storing the table entry before decrementing the count: 0 in the app.

Failed experiments that would otherwise be repeated: without the chained assignment every spelling of the first arm
(`while`, `if (!x) {} else`, `goto`, `confirm |= 1`) kept the `sltu`; `confirm++`, `volatile` and `do { } while (0)`
wrappers did not give the reload.

What is controlled evidence and what is one function: one function.
