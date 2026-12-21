---
title: A segmented draw loop's next x reuses the end parameter, and its step is divided before the segment width (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float -mno-check-zero-division
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 212-instruction draw helper of an N64 game
(display-list setup, then a rectangle drawn in strips when width x height x bytes-per-texel is over 0x1000, then two
closing commands). Saved under sn-n64-272-0004; exact under `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
-mno-check-zero-division` (its `0x1000 / (w * bpp)` is a bare `div $zero` with no `break`). The strip loop:

```c
if (arg6 * arg7 * bpp.v[arg9] > 0x1000) {
    diff = arg3 - arg1;
    count = (f32)arg7 / (0x1000 / (arg6 * bpp.v[arg9]));
    step = diff / count;
    n = (f32)arg7 / count;
    for (i = 0; i < count; i++) {
        arg3 = arg1 + step;
        draw(arg0, arg1, arg2, arg3, arg4, arg5, arg6, n, arg8, arg9);
        arg1 = arg3;
        arg5 += arg6 * n * bpp.v[arg9];
    }
} else {
    draw(arg0, arg1, arg2, arg3, arg4, arg5, arg6, arg7, arg8, arg9);
}
```

The source change, and the measured result before and after (scores, the judge used): fast_judge.py under the profile
above. A plain rewrite from the target: 2465 under the flags without the option, 470 with it (the saved best, tuned
under 0004, was 7555). The loop's next x in the end parameter `arg3` (the target keeps it in the same `$f22` that held
`arg3` on entry) instead of a local `next`: 470 -> 435 (and 55 -> 0 at the end). The difference a fresh local, divided
by the count BEFORE `n` is computed: 275 (diff local, `step` after `n`) -> 0. `step = arg3 - arg1; ... step /= count;`
(one local for both) puts both values in `$f24` (25); `step = (arg3 - arg1) / count` lets sched1 move the `sub.s`
after the `c.lt.s` (290). Packed colour bytes need `u16` parameters masked with `& 0xFF` (the target's `lhu` + `andi`).

Failed experiments that would otherwise be repeated: a separate f32 for the integer quotient (`q`) is not needed
(exact both ways); `(f32)arg7` in its own local, every order of diff/q/len: 275-435; -O1 and 0001/0004: 15866-19595.

What is controlled evidence and what is one function: one function, every score from the app's judge-worker; the
in-place-step and parameter-reuse rewrites are queued for the library (repair requests 1797888924-225c and
1797888924-f336).
