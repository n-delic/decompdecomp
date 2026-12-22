---
title: kmc indexed transform dot product loop
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

An N64 racing game's transform copy, 42 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged): a loop of three turns copies seven `f32[3]` columns (one from the second argument, six from the
third) into the first, then writes `dst->v[i]` as a dot product of three of the third argument's columns with the
second's vector.

The source change, measured by the app's judge:

- The saved best (m2c's loop over three `void *` cursors stepped by 4, written `label: {..} if (i < 3) goto label;`)
  scored 10: two float register rows in the last product.
- A counted `for (i = 0; i < 3; i++)` indexing the parameters as records of `f32[3]` members, each product written
  column times vector (`s2->m4[i]*s1->v[0] + ...`): 0.

Failed experiments that would otherwise be repeated (all 10 or worse on the cursor loop): swapping the third product's
operands (30), named temporaries for either operand or each product (30 to 60), reordering the sum (35 to 85), an
inline dot-product helper (10 or 30), reusing the sum's local in the tail copies (45 to 70). The indexed loop as a
`goto` loop scores 1470: the loop has to be `for` or `do`/`while`. Indexed with the vector written first, 60.

Why (from `.sched`/`.sched2`, a reading of the dumps rather than of the allocator's source): in the cursor loop the
last product's two loads tie in local-alloc, so the operand written first decides which gets `$f0`.

Controlled: the scores above. One function only.

Library route: `walk_counter_for` on the flat `do`/`while` form gives 20 and `allocation_lever` then 0; it gives no
child for the `goto` form (repair request 1797956725-e89c).
