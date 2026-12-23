---
title: An envelope lookup that old_agbcc leaves at 15 matches under agbcc
kind: function
compiler: agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 102-instruction Thumb leaf that steps a `u16` position through a table of `{u16 time; s16 slope; u8 value}` keys
(8 bytes each, after four `u8` header fields) and interpolates the byte value. The project default is `old_agbcc
-mthumb-interwork -O2`; this function was built with `agbcc -mthumb-interwork -O2`.

The source: typed records for the header, keys and voice; `t = (*pos)++`; `n = env->count - 1`;
`for (i = 0; env->key[i].time < t; i++) ;`; and in the last line the slope as a block local before the interpolation.
No `volatile`, fences or casts. The app judge scored it 0 under agbcc (saved score 840 before).

Under old_agbcc the same program stalls: 485 to 555 as first written, 15 after adding `volatile` header fields,
a volatile cast in the loop and `do {} while (0)` fences. The last difference was the register of one `ldrh` feeding
a `subs` (the load is merged into the subtraction and reloaded into another register). Tried and no help: hundreds of
pointer, index and tail spellings, inline interpolation helpers, `-g`, `-O1` and `prove_chain.py --families all`.
Under agbcc the register diffs of the old_agbcc near miss disappear with no source tricks.

So when a GBA near miss needs `volatile` or fences to get close under old_agbcc, judge it once under agbcc
(`fast_judge.py --toolchain agbcc`) before searching further. One function: a lead, not a rule.
