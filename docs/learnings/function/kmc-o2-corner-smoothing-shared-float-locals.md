---
title: A corner smoothing pass: adjacent byte tests unmerged, the factor at each pair update, and float locals the source shared (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 307-instruction N64 racer update, built with gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2. It does six things:
- Tests three height differences against 20.0 (`abs.s`, with a fourth `bc1t`/`bc1f` pair that re-reads the same compare).
- Copies four heights into a frame record and sums them.
- Builds four corners `f32 pts[4][3]` from a record table.
- Runs two smoothing loops over the three components, with factors from a 16-byte table row picked by a state byte.
- Clamps an alpha byte.
- Picks a flag call on three adjacent `s8` fields.

The saved best was m2c's draft, at 6445.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's own judge), confirmed by `compile_and_diff`.
- The typed rewrite came to 8420 at its first compile. Its record types were the wrong size: the strides `* 0x2C8` and `* 0x8B4` must be the records' sizes, or the `sll`/`subu` chains differ.
- The sizes padded, plus the three differences computed into locals before the `if` (all three loads and two `sub.s` come before the first `bc1t`) and the table factors read into locals before each loop: 2655.
- Each pair updated right after its own difference (`d = ..; p[0] += ..; p[3] -= ..; e = ..; ...`): 2105. The target reloads `p[3]` and `p[6]` after the store to `p[0]`/`p[9]`, which only happens when the store comes first.
- The alpha byte written through a pointer local, `alpha = D; if (..) *alpha = 0xEB; ...` (the target holds `lui; addiu` in `$a0` before the branch): 905.
- The factor at each update, `d = a - b; a += d * k; b -= d * k;` in place of `d = (a - b) * k; a += d; b -= d;`: 615. This is now decomp-repair rule `pair_update_factor_into_uses`.
- The first difference kept in the sum's variable (the target computes it straight into `$f20`, which is `sum`'s register): 585.
- `(bit >= 0) && (r->b1 == 0) && (r->b2 == 0)` on adjacent `s8` members became one `lhu` (GCC's `fold_truthop` merges comparisons of adjacent fields). Read through pointer arithmetic, `*(r->flags + 1) == 0`, the two `lb`s stay: 85. Index subscripts `r->flags[1]` merge just the same. The library's own fix is to stage the 0 through a local (`compound_compare_constant_local`).
- `buf.pts[k][i]` in place of a block-local `f32 *p = (f32 *) &buf.pts[0] + i;` read as `p[3 * k]`: 75. Only the address `addu` operand order changes.
- One local for both pairs' differences: 50.
- The lift (`h > 10 ? 2.0f : h * 0.1f + 1.0f`) in the second difference's local: 0.

The last two came from a script that renamed one float local onto another, wherever the two lifetimes don't overlap. Two assignments scored 0; every other assignment scored 10 to 40.

Failed experiments that would otherwise be repeated:

- Spellings of the block-local pointer itself all stayed at 10: `i + (f32 *) &a[0]`, `&a[0].x + i`, `(f32 *) a + i`, `&((f32 *) a)[i]`. Only inlining it into each use helped, in any form: `(INIT)[K]`, `((f32 *) a)[K + i]` or `a[K/3][i]`.
- Declaration order of the locals: a full move-one-line hill climb changed nothing (50 stayed 50).
- Computing the third difference before the second: 390.
- Writing the lift as `lift = 2.0f; if (!(h > 10.0f)) ...`: 2320.

What is controlled evidence and what is one function:

Every score is from the exact judge on this one function. Three pieces are general compiler behaviour, but here they were observed, not traced in the compiler source:
- the `fold_truthop` merge of adjacent field compares;
- that a scaled local takes its own pseudo;
- that shared float locals move global-alloc's choices.

From 75, `prove_chain.py --families all --max-judged 0` reaches 0 alone, with float_arm_merge, set_once_local_reuse, float_arm_merge and local_web_split.
