---
title: An in-place rotation pair's sum is written with the stored element's own product first, not in m2c's term order (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

The third of a game's three 43-instruction 3x3 matrix rotations, `void f(f32 s, f32 c, f32 *m)`, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`: rows 1 and 2 (element pairs 3/6, 4/7, 5/8). The target saves `$fs0..$fs2`
(`sdc1` at 0x0..0x10, frame 0x18) and stores 0xC, 0x10, 0x18, 0x1C, 0x20, 0x14. Its two siblings are recorded in
kmc-o2-rotation-pairs-one-shared-temp.md and kmc272-rotation-pair-update-shared-temp.md; this entry adds one
controlled point about the order of the sum's terms.

The source change, and the measured result before and after (scores, the judge used):

m2c preloads the six elements into temporaries and writes the sums with their terms in either order; in this draft the
sum for element 7 was `(m4 * s) + (m7 * c)`, the other element's product first. Written from the matched sibling's
spelling, exact on the first compile (the app recorded 939 -> 0):

```c
f32 t;
t = m[3] * c - m[6] * s;
m[6] = m[6] * c + m[3] * s;
m[3] = t;
/* the same for 4/7 and 5/8 */
```

Each row below is judged with the app's standalone judge (`fast_judge.py`):

| source | score |
| --- | --- |
| saved best (m2c temps, `volatile` stores, a `do { } while (0)` copy) | 939 |
| that draft with the scaffolding removed | 1864 |
| six loads into locals, then stores pair by pair | 987 |
| the t-form, sums written `m[6] = m[3] * s + m[6] * c` (m2c's term order) | 637 |
| the t-form, sums written `m[6] = m[6] * c + m[3] * s` | 0 |

So a rewrite to the t-form has to emit the sum's terms in a fixed order (the stored element's own product first,
the form all three matched rotations share), not copy the order m2c happened to write.

Failed experiments that would otherwise be repeated:

- decomp-repair main (a current `decomprepair` build): 121 children of 335 families on the scaffolding-free draft,
  all judged; best 1656 (`single_use_inline`), none near the t-form. The rewrite is repair request 1797919651-ee9b
  (and 1797912071-4d18 for the sibling); a JSON rule can't check that the temporaries hold the elements' old values.

What is controlled evidence and what is one function:

The 637 versus 0 pair is controlled: the same t-form source with only the three sums' term order exchanged.
Everything else is this one function.
