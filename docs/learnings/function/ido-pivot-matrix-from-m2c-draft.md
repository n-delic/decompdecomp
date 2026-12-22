---
title: IDO -O2, a scale-rotate-translate matrix about a pivot, from m2c's own draft to exact
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 149-instruction N64 float matrix builder.
Three angles are read from a record, turned to radians by one `f64` global (`cvt.d.s`, `mul.d`, `cvt.s.d`), passed to a
sine and a cosine each, and multiplied into nine elements; the translation row is the position minus the matrix times a
pivot. The app held it at 18358 under `-O1 -mips2`, although the target shows `-O2` (`sdc1 $f20` saves, filled delay
slots, no home reloads). The next function in the file, matched, is the same builder without the pivot.

The source change, and the measured result before and after (scores, the judge used): written by hand from that
neighbour, 117 on the first try and 0 after the operand order of three sums and one declaration (isolated judge, then the
app's exact trial, applied with `suggest`: the function's profile went from `-O1` to `-O2`). m2c's untouched draft was the
better start all along. What it needed (isolated judge):

- 6208 -> 2344: the three fields read first, then `a *= K; b *= K; c *= K;` (`float_fields_read_before_shared_scale`). The
  target loads each field into the register its scaled value comes back to.
- 2344 -> 384: the three dot products of the translation row computed into locals before the first store, `tx = m->m00 * px +
  m->m10 * py + m->m20 * pz; ... m->m30 = p->x - tx;` (`pivot_dot_sums_before_stores`). The elements are read through the
  pointer the stores go through, so uopt cannot move a sum over a store: three sums finished before the first `sub.s`
  means three locals. m2c writes the third store after the constants (`1.0f`), where the scheduler left it.
- 384 -> 4 -> 2 -> 0: `m2c_field_record_view`, `ido_sp_frame_gaps`, `write_only_slot_promote`, already in the library.

Two spellings that decide operands and colours only:

- A row pointer (`f32 (*m)[4]`, `m[1][0]`) gives the last sums `add.s` operands the other way round (23 register rows,
  115). Named members (`m->m10`) are exact with the plain left-to-right sums; with subscripts only
  `m[2][0] * pz + (m[1][0] * py + m[0][0] * px)` is.
- With the row pointer changed to members, the products shared by two elements (`cc * sa`, `sc * sa`) held in locals score
  635. One of them written out at its uses is still 635; both together are 0 (`float_product_local_written_at_uses`). In
  m2c's draft, with its other temporaries, they do not matter.

Failed experiments that would otherwise be repeated: the sums accumulated with `+=` (2645); the sums inside the stores
(2500 to 2780); the fields used from the record instead of locals for the scale (3415); chaining from the `-O1` saved
best under `-O2` (9169 -> 7730 at the cap of 400), whose search had dropped the cosines' argument and read the wrong pivot
field. `prove_chain.py --flags=-O2` replaces the whole flag string and judges another profile: pass all of it.

What is controlled evidence and what is one function: each step above was undone alone on the exact source and the rule
named brings it back to 0 (4891 for the field reads, 2780 for the sums, 635 for the products). That a pointer to rows and a record
order a sum's operands differently was also seen on a matrix concatenation
(ido-o2-matrix-concat-frame-records-named-members.md). The rest is one function.
