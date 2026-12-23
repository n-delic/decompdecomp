---
title: a guard inline that takes the tested global as its argument loads the index twice (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 142-instruction high score table insert, `old_agbcc -mthumb-interwork -O2`. Its guard loads a `u8` global with
`ldrb` three times before the first compare of a table score: once for the `<= 13` range test, twice for the `* 3` of
the row index, and leaves -1 or 0 in a register that the caller tests with `cmp r0, #0`.

The source change, and the measured result before and after (scores, the judge used):

The guard became a `static inline` function that takes the global as a `u8` parameter, tests the parameter and indexes
the table with the global itself:

```c
static inline s32 qualifies(u8 stage) {
    if (stage <= 13)
        return table[gStage][2].score <= gScore ? -1 : 0;
    return 0;
}
/* caller */ if (qualifies(gStage)) { ... }
```

App judge: 2280 with a no-argument guard (volatile cast on the range test), 40 with the parameter form, 0 after the
function's last copy loop got its own `u8` counter in place of the first loop's (a register swap between the counter
and the row address).

Failed experiments that would otherwise be repeated:

`r = 0; if (...) r = -1;` in place of the ternary stayed at 275. `volatile` on the global, the flat
`table[x * 2 + x + 2]` index and `do {} while (0);` between the range test and the index did not give the two index
loads with the constant column folded into the base offset.

What is controlled evidence and what is one function:

One function, accepted byte-identical. That a parameter keeps the range test's value apart from the later read is the
inference from it, not an isolated experiment.
