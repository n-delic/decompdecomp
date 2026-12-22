---
title: A shared failure return between the success return and the fallthrough success (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 70-instruction N64 model loader, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target ends
`bnez $v0,end; li $v0,1 / j end; move $v0,$zero / li $v0,1`: a nested check returns success, a failure block follows
(an earlier guard branches into it), then the fallthrough success.

The source change, and the measured result (exact judge): the saved best (640; 480 once `-g` is added) had
`if (f() == 0) { return 0; } return 1;` inside `if (flags & 0x18)` and a closing `return 0;`. Writing
`if (f()) { return 1; } fail: return 0;` and replacing the closing `return 0;` by `goto fail;` scores 0.
decomp-repair rule `shared_failure_return_goto` (#4603) does both at once.

Failed experiments: each half alone (480 and 410); `if (f() != 0)`, `return f() != 0` shapes compile to `sltu`
(410); returning another value in the earlier zero check (`temp`, `(u8)temp`) folds to the same code.

What is controlled evidence and what is one function: one function, measured with the judge.
