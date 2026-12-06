---
title: agbcc early return keeps parameter copy
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

A GBA function of 20 instructions, `old_agbcc -mthumb-interwork -O2`, saved best at 110: the target copies the
parameter twice (`adds r2, r0, #0; adds r1, r2, #0`) and reads one field through `r1` after a join, the rest through
`r2`. The draft was m2c's `if (a || (v = x, v == 0)) { if (c) { v = y; goto L; } } else { L: s = v; }`.

A local alias of the parameter alone was propagated away (110): in the `-dj -ds` dumps cse1 deletes the copy and reads
the parameter after the join, because the join label had one jump to it. Writing the `else` store as an early return
(`if (!a) { v = x; if (v != 0) { s = v; return; } } if (c) ...`) gives the join two ways in; jump2 still cross-jumps the
two stores. Either edit alone: 110. Both: 0 (app judge). That the second use of the label is what stops cse is read
from the dumps and this result, not from the compiler source.

Failed experiments that would otherwise be repeated: two alias locals, a pre-decrement test, and a `static inline`
helper for the flag test (all 110).

One function. decomprepair `shared_store_early_return` emits the combination as its first child.
