---
title: Two member stores whose values are both computed before either store (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An 86-instruction N64 function (farthest pair of points, then the radius around their midpoint). The target computes both
midpoint coordinates before storing either: the second `mul.s` comes before the first `swc1`, and both stores sit after the
`maxd * 0.25f` set-up. `center->x = ...; center->y = ...;` cannot give that order, since the first store may alias the
second value's loads.

The source change, and the measured result (app judge; exact, saved with `suggest`): `cx = ...; cy = ...; center->x = cx;
center->y = cy;`. With it: `-g`, `pts[i]` in place of a `pi = &pts[i]` local, each difference written
`dx = pts[j].x; dx -= pts[i].x;` and the three statements of a distance on one line. Saved best 1130 (925 under -g) to 0.

decomp-repair: rule `paired_member_stores_values_held` (PR 4733), then `debug_product_operands_line_join`,
`element_pointer_web_index`, `compound_operand_split`, `minus_step` reach 0 from the saved best under -g.

What is controlled evidence and what is one function: the block form was compared against the two plain stores on the same
source (555 to 20). One function.
