---
title: path length sum with a zeroed axis, written from the target (KMC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 165-instruction N64 function that sums the
lengths of the steps along a list of `s16` points, from one index to another, wrapping once through a start index read
from a record table (two near-identical `do` loops). Each pass calls a "next entry" function, takes the difference of
two 6-byte points into a stack `f32 v[3]`, zeroes `v[1]` and adds `sqrtf` of the squared length (`sqrt.s`, `c.eq.s`
and the errno call: the builtin). The function's own profile, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`.

The source change, and the measured result before and after (scores, the app's standalone judge): the saved best (5057
in the app, 5047 standalone, 35 attempts by small models, with a `-ffast-math` attempt at 2602 kept) was m2c's spelling:
`if (dist != dist) dist = sqrtf(tmp);`, a hand-reduced byte offset `j = i * 6; .. j += 6;`, `s16 *a, *b` byte-offset
pointers and `tmp = (v[0] * v[0]) + 0.0f + (dz * dz);`. Plain C written from the target judged 290 at the first
compile: a `TrackPoint { s16 x, y, z; }` record (any name), `v[i] = P[next].x - P[i].x;`, `v[1] = 0.0f;` and then
`sum += sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);`. The target's `add.s $fv1, $fv1, $fs1` with a loop-invariant
zero is `v[1] * v[1]` after the store of 0.0f (CSE reads the stored constant back and folds the square). The last 290
was the head: `end = to; if (to < from) end = D;` gives the end and the argument the other saved registers and
recomputes the comparison; `if (to < from) { end = D; } else { end = to; }` after `if (to < from && to < start) return
-1.0f;` is exact (the target's duplicated `beqz $a1; move $s2, $s3` is jump threading of that second test, the
comparison kept in `$a1`). `default_into_else` takes the 290 to 0 by itself.

From the saved best, edit by edit: the NaN guard dropped 3477; the head as guard plus if/else 3257; the length read
from `v[]` with `v[1]` zeroed before it 670; the offset `j` written as `i * 6` at its read 550; no `a`/`b` pointer
locals (each read through `P[sp20 * 3 + k]`, or the byte-offset cast written at each read) 0. Records with `a`/`b`
kept as `TrackPoint *` locals stay at 550: the pointer locals are the difference, not the record.

The library alone from the saved best (prove_chain, uncapped) stalled at 510; with three rules (decomp-repair:
`do_while_stepped_offset_product`'s new site for an offset started as the counter's product, and the new
`nested_guard_return_split_else` and `embedded_assign_temp_inline`) its chain reaches 0 from the saved best in fifteen
steps: the head rule at step 3 (1520 -> 1310), the offset site at step 9 (375 -> 315), `embedded_assign_temp_inline`
(255 -> 250), then `pure_temp_inline` and `statement_slide` (0). From the state where the chain without it stopped at 5
(`(b = X)[0]` then `b[1]`, `b[2]`), `embedded_assign_temp_inline` alone is exact; un-embedding `b = X;` alone is 295.

Failed experiments that would otherwise be repeated: the stepped offset written as the counter's product at the top of
the body (`j = i * (6);`, the existing rule's form) starts the chain at 5207 and stalls at 460; the inline product at
the read is the step that helps. A `wrap = to < from;` local was exact too, as was `end = (to < from) ? D : to;`; a
nested `if (to < from) { if (..) return; end = D; }` with `end = to;` before it judged 420.

What is controlled evidence and what is one function: one function, matched in the app (score 0). The chains were run
with `prove_chain.py` and `DECOMP_REPAIR_RULES` pointing at the unmerged rules; the Deep Permuter was not run.
