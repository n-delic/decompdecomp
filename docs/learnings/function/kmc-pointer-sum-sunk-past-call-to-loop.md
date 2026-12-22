---
title: A pointer sum set before a flag load and a call sits after them: sink it to the loop that uses it (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 76-instruction N64 text-fitting routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile):
measure a string, copy it, take its length `n = len(s)`, set a cursor `q = s + n`, a two-byte-text flag
`flag = (*s == 0xFF)` and `limit = width - measure(ellipsis)`, then trim characters in a `do { } while (1)` loop
that steps `q--`. The saved best had every instruction right but one reordered pair: the target computes the
cursor (`addu $s3,$s1,$s2`) after the flag's `lbu` and the next call's `move $a0`, ours before them.

The source change, and the measured result before and after (scores, the judge used):

`q = (void *) ((n) + (s32) arg0);` moved from right after `n = ...;` down past `flag = ...;` and the
`limit = ... measure(...)` statement, to just before the loop that first uses it: 60 -> 0 (the app's judge,
matched). Moved past the flag only (one statement): 60. With a sum the scheduler sees only after the call's
argument set-up, sched1 puts its `addu` where the target has it; one statement higher it still lands first.

Failed experiments that would otherwise be repeated:

Earlier agents tried four spellings of the sum (`&arg0[n]`, `n + arg0`, `arg0; q += n`): all one score, the
operand order of the `addu` wrong. Written cast-free (`q = arg0 + n;`) the same sink gives 5, not 0: the cast form
`(s32) arg0` added to `n` is what gives the target's `addu $s3,$s1,$s2` operand order, so keep the saved best's
spelling and move it.

What is controlled evidence and what is one function:

One function, judged in the app. The library family that offers this move, decomp-repair `assignment_use_sink`,
refuses the statement because its value has casts (`(void *) (` reads as a call, the cast's type names as
operands); a builder request is on the repair list (1797897605-c06d) to let casts through.
