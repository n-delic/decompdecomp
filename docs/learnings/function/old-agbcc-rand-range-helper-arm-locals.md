---
title: old_agbcc random-range helper takes one difference local per arm
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A GBA object routine (108 instructions, `old_agbcc -mthumb-interwork -O2`) picks two speeds, each in a range read
from a table. The target repeats one shape: compare the bounds, subtract into a saved register before calling the
random function, call the modulo function, add the lower bound.

Writing that as one `static inline` helper used twice, with `d = hi - lo;` before the call, was right in every
instruction. With one `u32 d;` at the helper's top the app scored 80 (16 register rows: the lower bound and the
difference exchanged r4 and r5). Declaring a `u32 d` inside each arm scored 0:

```c
if (a < b) {
    u32 d = b - a;
    return randModulo(randNext(), d) + a;
} else if (b < a) {
    u32 d = a - b;
    return randModulo(randNext(), d) + b;
}
```

The m2c draft it replaced scored 3295, and `prove_chain --families all --max-judged 0` found no improving child
among 2418.

The library's `local_web_split` writes this split when asked about the helper, not about the function that inlines
it, so `prove_chain` from the 80 source found nothing. That is one case. Why the two locals allocate differently
was not checked in the compiler's source.
