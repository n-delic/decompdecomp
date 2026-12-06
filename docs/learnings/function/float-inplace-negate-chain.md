---
title: float temporaries negated or chained in place
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

A 213-instruction N64 menu handler (a float spin angle from an input bit and a slide offset, three calls and two
float-argument callees), saved at 2535 under the plain profile and 765 under `-g`. Built with
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.

From m2c's draft (765, judged under `-g`) to 0, as one edit list:
- 765 -> 365: `prove_chain.py --families all --max-judged 1600` (statement_slide, allocation_lever,
  same_line_store_reverse, merge_disjoint_temporaries); a second 1600 only reached 360 (float_chain_stage).
- 365 -> 115: the per-arm temporary `var_fs1_2` negated after the join (`x = -t;`) written as both arms assigning `x`
  and one `x = -x;` after them; the same for the two negated literal arms (`x = -1280.0f` / `x = -(E)` became
  `x = 1280.0f` / `x = E` then `x = -x;`: the target loads 1280.0f and negates it at run time); and
  `v = (w * g) / 2.0f; w = v;` as `w = w * g; v = w / 2.0f; w = v;`.
- 115 -> 0: `t = 3.1415925f; ...; t -= (1.5707963f - v);` (a temporary that only the final `v = x78 -/+ t` reads) as
  `v = 1.5707963f - v; v = 3.1415925f - v;`, `v` being only assigned afterwards.

GCC 2.7.2 keeps one register per source variable, so each extra temporary is an extra register and moves every float
register after it; the target had none of them. The 4 rewrites are decomp-repair `float_inplace_negate_chain`
(`negate_after_arms`, `negate_arm_literals`, `product_quotient_in_place`, `chain_into_dying_operand`).

Failed: reaching it with the library as it was. From the 765 draft the full chain stops at 365, and from there at 360.

Controlled evidence: none beyond the unit tests; the match itself is one function (verified by the judge, exact).
