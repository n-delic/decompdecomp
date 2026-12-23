---
title: Identical then-arms in several switch cases kept apart by the join's call in both arms (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu handler of 790 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, frame 0x30 with a 0x18-byte
text buffer at `0x10($sp)`. A five-case `switch` draws a page of labels; four of the cases end the same way:

```c
if (table[K] + 1 >= 4) {
    sprintfFormat(buf, S1);
} else {
    sprintfFormat(buf, S2, table[K - 1] + 1);
    applyValueByMode(X, Y, buf);
    G += 0xA;
    sprintfFormat(buf, S3, table[K] + 1);
}
applyValueByMode(X, Y, buf);
G = 0x6E;
break;
```

In the target every case keeps its own then-arm (`bnez` over it, `jal sprintfFormat`, `j` to the shared tail), while
the else arms' last `sprintfFormat` and the tail `applyValueByMode` are merged into one copy that the other cases
jump to. Then two button arms, each a five-case `switch` of `spawnActor` plus two `setBankSlotWord` calls, whose last
calls are cross-jumped the same way.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge); the final source was recorded as matched by the app.

| step | edit | alone | chained |
| :-- | :-- | --: | --: |
| E1 | m2c's `extern s16 D[]` read only as `D[0]` written as a scalar `extern s16 D;` (it had put `&D` in `$s0`) | 10731 | 10731 |
| E2 | m2c's `goto block_28;` from three cases into a label inside case 0's else arm: the labelled `sprintfFormat` written in each case | 6851 | 2831 |
| E3 | m2c's `t = G; if (t != 0) { if (t == -1) {..calls..} if (t == 1) {..} }` read from `G` each time: the target reloads `G` after the first arm's calls; the local took `$s0` | - | 2400 |
| E4 | the join's `applyValueByMode(X, Y, buf);` written at the end of both arms of each case's `if`/`else` | - | 0 |

At 2400 the only rows left were three cases' `sprintfFormat(buf, S1)` then-arms: ours had `beqz` into case 4's copy,
the three copies deleted. With the call after the join, each case's then-arm ends `jal; j join`, identical across
the cases, and jump.c's cross-jumping merges them. Written in both arms, the arms end in different calls before the
merge of their tails, and the target's layout comes out. Hypothesis, not checked in jump.c: the tail merge happens
in the same pass, after the arms' chains were compared. Writing the call into the case-4 arm only was also 0 (the
copies of cases 0-2 then have no partner); the other single cases stayed 2400.

A clean rewrite from the target (scalar globals, `s8 *` for the byte table, string externs as `char[]`) judged 2400
at once; E4 was the last step either way.

The library: `extern_zero_index_to_scalar` has E1. E4 is decomp-repair rule `join_call_into_both_arms` (PR #4742):
`call_into_each_arm` declines here because it only moves a call whose arguments the arms assign. E2, E3 and m2c's
staged call arguments (`a = X; b = Y; c = buf; f(a, b, c);`, neutral but needed for the rule's site) are repair
request 1797984583-14b0.

Failed experiments that would otherwise be repeated:

- The arms swapped, `if (table[K] + 1 < 4) { .. } else { sprintfFormat(buf, S1); }` with the join's call after: 4000.
- An early `break` in the then-arm (`sprintfFormat(buf, S1); applyValueByMode(..); G = 0x6E; break;`, the rest
  after the `if`) is also 0: the same cut of the shared tail.

What is controlled evidence and what is one function:

One function. Each step is measured alone and chained (above); the rule's `all` child reaches 0 from the 2400 source
and gives no child on the m2c draft or on the matched source.
