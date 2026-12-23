---
title: A per-slot target setter, one local per target register role and float terms grouped by result (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

A 1,290-instruction N64 function over two record arrays and eight `s16`/`f32` frame arrays, its best an unedited m2c draft.
Scores are the isolated judge's (`fast_judge.py`), the function's own profile. The app had not judged the exact source when
this was written.

| source | score |
|---|---|
| m2c's draft | 77636 |
| rewritten from the target: typed records, `for` loops, one frame array per slot range | 10085 |
| a row pointer local set before the inner loop, two neighbour reads in place, float terms as statements | 4600 |
| each float result right after its own two terms, the groups in the target's order | 1770 |
| a squared distance in one local, the first and second read of one element in separate locals | 1220 |
| the order entry read into an `s16` local before the float subtraction | 220 |
| one local per target register role | 10 |
| `for (i = 0, n = 0; ...)` for `n = 0; for (i = 0; ...)` | 0 |

What decided each:

- **A target that builds a float constant in a saved integer register before a loop** (`lui $s5; ori $s5` outside, `mtc1 $s5,
  $f16` inside), where ours builds it inside and has a frame 8 bytes smaller: loop.c hoists a constant by its savings times its
  lifetime. Two terms that share the constant must have another group between them. Moving one statement at a time stops at
  3785; the 720 orders of six terms, each result placed as soon as its terms are ready, give 1770.
- **44 register rows with nothing else wrong:** the target kept unrelated short lives in one register, so they were one
  local. Four roles in `$a3` on one local, the inner counter also holding a neighbour read, one counter for every loop. Some of
  the four alone scores 500 or more, all four 10. `alloc_roles.py` gives each value's target register; enumerating the
  partitions of the disjoint locals inside each register took 400 judged variants.
- **A constant loaded before a loop and never used** marks an `if`/`else` with identical arms: without it 830.

Failed: strided arrays per field for record members (no change, field by field and all together); an `s32` local for the
neighbour read (448 to 648) and a fresh `s16` one (1115).

The table is one function. The hoisting rule is loop.c's, read from the output here and not from a controlled test.

On the repair list: 1798039547-fa68 (locals by target register) and 1798039547-eebf (term groups). The last step is
decomp-repair's `constant_store_into_for_init`.
