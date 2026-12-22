---
title: An in-place pair update that m2c drafts from six preloaded temps is one shared temp per pair, every pair at once
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 43-instruction N64 float leaf that rotates three column pairs of a matrix in place by a sine and a cosine
(`f(f32 s, f32 c, f32 *m)`: pairs 0/3, 1/4, 2/5), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. m2c's draft, and the saved
best after many attempts (742), loads all six floats into temps first and then stores six results computed from them:

```c
a = m[0]; b = m[3]; ...                /* six loads */
m[0] = (a * c) - (b * s);
m[3] = (b * c) + (a * s);
...                                    /* the pairs in any order, products in either operand order */
```

The diff: a frame of 0x20 where the target has 0x18 (an extra `sdc1/ldc1 $f26`), twelve register rows, and the stores in
another order (the target stores 0, 4, 0xC, 0x10, 0x14, 8 and reuses `$f24` for three results).

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), each row one change from the saved best; the app recorded the last as 0:

| source | score |
| --- | --- |
| saved best (temps, `void *` with `M2C_FIELD`) | 742 |
| same temps, `f32 *` subscripts | 757 |
| temps kept, each pair stored second-member first | 1377 |
| temps kept, loaded per pair just before its stores | 1377 |
| one pair as `t = X * c - Y * s; Y = Y * c + X * s; X = t;`, the other two as m2c | 757 |
| all three pairs that way (one `t`), `M2C_FIELD` kept | 0 |
| all three pairs that way, m2c's six loads left in place unread | 0 |

```c
t = m[0] * c - m[3] * s;
m[3] = m[3] * c + m[0] * s;
m[0] = t;
/* the same for 1/4 and 2/5 */
```

The fields are read where they are used, not through the temps, and the first member's new value waits in one shared
temporary. The matched rotation about another axis just before it in the ROM is written the same way: read the
matched neighbours first (`neighbours.py`), since this was exact on the first compile from its spelling.

Failed experiments that would otherwise be repeated:

- Typing the pointer (`f32 *`) without changing the statements: 757.
- Any order of m2c's temps and stores: 1377 or worse.
- `prove_chain.py --families all` on the saved best: one step (`commute_factor`, 742 -> 737), then nothing in 400 judged
  children. One pair alone is worse than none, so a greedy chain cannot reach it; the rewrite must change every pair in
  one child. Repair request 1797919651-ee9b asks for it (it needs a check that the temps hold the fields' old values,
  which a JSON rule cannot make today).

What is controlled evidence and what is one function:

One function; the table is controlled (one change at a time, the same judge). Why the temps cost a register and a
frame slot is not traced in the compiler's passes: a hypothesis is that six long-lived float pseudos set before the
first store outrank the products in global.c, where the field reads are cse'd values that live only to their products.
