---
title: IDO -O2 look-at frame builder: float records, a whole 12-byte copy, one f32 for length and reciprocal, zero stores last
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 130-instruction N64 look-at frame builder: the difference of two points normalized, a cross product with an up vector,
its length from a `sqrtf` call, a fallback side vector read from a global when the length is under 1e-6 (`c.lt.d`), else
the reciprocal (`div.d`, `cvt.s.d`), the side vector saved to that global, a second cross product, then a 4x4 float matrix
stored through the first parameter. The project default is `-O1 -mips1`; earlier work stayed there (best 5908 after 154
attempts) or under `-mips3` (4795). The target loads a double with `ldc1`, so it is `-mips2` or higher, and it uses its loads
at once, so it is `-O2`. The function's own profile is now `-O2 -mips2`.

Plain C with a three-float record for each vector was 790 at the first try and 0 with the zero stores moved. The same result
from the m2c draft, one edit at a time (isolated judge, cumulative; the app's judge confirmed the 0):

| edit | score |
|---|---|
| m2c draft under `-O2 -mips2` | 9664 |
| stray call arguments dropped (`callee_arity_trim`) | 7988 |
| the 12-byte copies as one record assignment each (`split_word_triple_record_copy`) | 6541 |
| `sp44/sp48/sp4C`, `sp38/..`, `sp2C/..` as three float records, highest offset first | 670 |
| the components' temporaries and a dead spill copy dropped | 530 |
| the `f64` length as the `f32` that then holds the reciprocal | 460 |
| stores in source order: the last vector, then the three zeros, then 1.0 (`store_adjacent_gather`) | 0 |

What to take from it:

- m2c splits a record copy by the type each word is read with (`f32` for the first, `s32` for the others). IDO's copy goes
  through `$at` (`lw $at; sw $at; lw $t5; sw $t5; lw $at`): write the record assignment.
- At IDO `-O2` a `f32 v[3]` local and a `{ f32 x, y, z }` record are different code: with everything else exact the arrays
  score 265 (float registers only) and the records 0. The declaration order alone is 17.
- m2c's `f64` length and its spill name (`sp18 = v.y;`, never read) take frame homes the source had not: with the stores
  in order, the component temporaries alone change nothing (73), the length alone gives 53, all of them 0.
- Zero stores that all come after the last vector's are written that way in the source: putting each row's zero in its own
  row is 790.

Failed: struct locals under `-O1` or `-mips1` (14353, 11952): the right shape under the wrong level scores worse than the
search's scaffolding, so judge the level first. On the state at 73 none of the library's 2,592 children improves, nor
do the merges of the best eight.

Library: decomp-repair rules `split_word_triple_record_copy`, `normalize_magnitude_in_place`, `unread_scalar_copy_drop`.
Arrays to records is on the repair list (1797944476-1b8d): a rule cannot yet ask whether a name is declared `f32 v[3]`.

The table and the array/record comparison are controlled on this one function; why IDO allocates the two differently is
not known.
