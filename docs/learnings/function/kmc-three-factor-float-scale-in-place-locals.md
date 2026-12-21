---
title: a three-factor float scale is in-place locals with the last product in the multiplier's (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction N64 music-volume getter (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a signed byte global
converted to float, divided by `40.0f`, multiplied by `32760.0f` and by a float global, truncated and returned. m2c
wrote it as one return, `return (s32) (((f32) B / 40.0f) * 32760.0f * G);`. The diff was 7 float register rows: the
target's `div.s $f0, $f2, $f0` (the quotient in the divisor's register), and the last `mul.s $f2, $f0, $f2` (the
product in the register the global was loaded into), `trunc.w.s $f0, $f2`.

The source change, and the measured result before and after (scores, the judge used):

The divisor and the multiplier as locals updated in place, as the matched neighbour (the same scale without the
third factor) has them, then the last product into the multiplier's local:

```c
a = 40.0f;
a = (f32) B / a;
b = 32760.0f;
a = a * b;
b = a * G;
return b;
```

The in-place chain alone (`... a = a * b; return a * G;`): 35 -> 15 (only the last product's rows left). With the
product into `b`: 0 (fast_judge, then the app's judge: matched). The same in a block of its own (what a rule writes)
also judges 0. local-alloc ties each product to the operand that dies in it; writing the result into the
multiplier's local gives that register (hypothesis, not read in local-alloc.c). decomp-repair rule
`float_scale_divisor_result_guard`, three-factor site (#4018).

Failed experiments that would otherwise be repeated:

- The neighbour's form with `b = a * b;` (product into the multiplier's local at the second step): 45.
- `b = gMsgSignal; b = a * b;` and `b = gMsgSignal * a;`: 5 each. A third local `c = a * G`: 15.
- Only the divisor in a local, or only the converted byte in a local: 35 (no change).

What is controlled evidence and what is one function:

One function; its two-factor neighbour matched with the same in-place divisor (`float_scale_divisor_result_guard`).
