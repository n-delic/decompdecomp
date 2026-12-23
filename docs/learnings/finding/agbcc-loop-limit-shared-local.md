---
title: agbcc: a loop limit held in a reused local, for the register of its latch load
kind: finding
compiler: agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 132-instruction Thumb function with an `s8` loop counter compared with a `u8` global: `for (i = 0; i < G; i++)`.
Every row matched except the latch's `ldrb rN, [r5]; cmp r0, rN` (register `r2` in ours, `r4` in the target).

Why (read from agbcc's `-dg` dump and `reload1.c`): in the `for` form the `u8` load is folded into the compare
(`(subreg:SI (mem:QI))`), so the register is a reload register, taken round robin from the spill set (`r0`, `r2`), and
no source spelling of the compare changes it. To get `r4` the load has to stay a real instruction into the long-lived
local that already lives in `r4` (the same `u32` the body used for its relocation base and a member pointer).
Combine merges it into the compare again whenever that local dies there, so the latch needs a basic block boundary
between the load and the compare that a later jump pass removes:

```c
i = 0;
if (i < G) do {
    ...body, which assigns k...
    i++; n = i; k = G; if ((u16) k & 0x10000) k = 0;
} while (n < (s32) k);
```

`n = i` puts the counter's sign extension (`asrs`) before the limit's load, as the target has it. Judge scores on the
function (app judge, `agbcc`): the `for` form 10, without the check 10, without `n = i` 895, all together 0.
`old_agbcc` gives 10 on the same source. The check is always false and is compiled away.

Failed: every spelling of the compare (casts, comma and statement expressions, inline getters, volatile: 10 to 5000),
assigning `k` in the body's tail without the branch (210), empty `if`/`do {} while (0)` boundaries (10).
