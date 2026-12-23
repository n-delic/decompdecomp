---
title: A 4x4 cofactor matrix is exact with its input fields in locals and its stores column by column (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 763-instruction straight-line N64 leaf under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: it writes the 4x4 cofactor
matrix of one `f32` matrix into another, 16 stores of six triple products, every other one negated. Under `-mfp32` most
values spill (a 0x288 frame, single words 8 bytes apart, matrix fields in GPRs moved with `mtc1` at each use). Signs in the
target: every input field is loaded once, though the output is stored through another pointer.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft, which was also the saved best after 66 attempts, scored 50867. Written as `f32 m00 = m[0]; ... f32 m33 = m[15];`
and then `out[0] = m11 * m22 * m33 + m12 * m23 * m31 + ...;`, one statement a store in the order 0, 4, 8, 12, 1, 5, 9, 13, 2, ...,
it judged 0 at the first compile, and in the app (byte-identical, linked).

The spill slots give the statement order: the lowest slot each store's own products use rises in source order
(`0xC` for `out[0]`, `0x6C` for `out[4]`, `0x8C` for `out[8]`, `0xB4` for `out[12]`, `0xDC` for `out[1]`, ...). The order
of the target's `swc1` instructions is the scheduler's and says nothing.

The same result by mechanical edits of the draft, every `temp_*` and `spXX` replaced by its definition:

| temporaries folded, and | score |
|---|---|
| input locals, the draft's store order | 76577 |
| input locals, stores in index order | 83807 |
| input locals, stores in column order | 5 |
| the same, and `m[10] * m[5]` written `m[5] * m[10]` at its first use | 0 |

Failed experiments that would otherwise be repeated:

- The exact expressions and order with the fields read in place (`m[5] * m[10]`): 95328. GCC 2.7.2 forgets every loaded
  field at a store through another pointer, and loads it again.
- The 16 results held in locals and stored at the end: 1204; in a `f32 r[16]` copied by a loop: 94434.
- `straight_line_temp_flatten` and `store_expression_form` make no child from the draft; `commute_factor`,
  `commuted_factor_sites` and `or_operand_commute` do not improve the 5. Repair request 1798034823-f723 (a module, with its
  one-`return` sibling 1797989779-5d7b).

What is controlled evidence and what is one function:

One function; the tables are one judge, one edit apart. A higher score than the draft's is no evidence against a fold here:
each step alone is worse. The determinant next to it matched by the same fold
(docs/learnings/function/kmc-determinant-m2c-temporaries-folded.md), without input locals because it stores nothing.
