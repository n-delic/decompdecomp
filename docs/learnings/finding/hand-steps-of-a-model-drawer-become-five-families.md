---
title: hand steps of a model drawer become five families
kind: finding
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 (and -mfp32)
evidence: controlled
date: 2026-12-03
---

A 2,000-instruction N64 model drawer (SN GCC 2.8.1 `-O2`, the function's own profile `-mfp64`, judged under `-mfp32`
too) took seven hand steps from a score of 9890 (7435 under `-mfp32`) to 5965 (3485). Each step was reverted from the
matched source on its own, every library child of the reverted source was generated (about 10,000) and scored by the
text distance to the matched source, and the family that put the step back was run alone with `prove_chain.py
--families <name>` (and `--fp-flip`).

What each step is, the score of the source without it, and what restored it (own profile / `-mfp32`):

- m2c's byte cursor over a global table (`char *p; p = &D; *(s16 *)p = x; p += 2;` with a counter stepped beside it)
  written as `D[i]` with `extern s16 D[];`: 6375 -> 5985 / 3895 -> 3505 (-390; the other 20 are an unrelated operand
  order). New family `global_cursor_array_index`. The cursor is one more pseudo live across the loop (a saved
  register) and the lone `s16` is not an array; the index form gives the compiler the counter's own address
  arithmetic.
- Two clamps of a rectangle's coordinates written `aa = a; if (aa < 0) aa = 0;` and used once each in a command word,
  written `((a > 0 ? a : 0) & 0x3FF)` in the word: 6925 -> 5965 / 4445 -> 3485. New family
  `clamp_local_ternary_inline`. The statement form puts a branch between the operand loads and the shifts.
- One loop counter shared by two loops, a local per loop: 6050 -> 5965 / 3570 -> 3485 (-85). New family
  `sibling_block_local_split`. Its other children go much further on this function (splitting a different shared
  temporary scored 4815 / 2335), which is a lead for the function, not a result of this entry.
- A function-scope display-list cursor (`GfxCmd *_g;`) that two blocks set first, declared in each block like the
  forty others, and an unused scaffolding temporary dropped: 6905 -> 5965 / 4425 -> 3485 (-940). New family
  `function_local_block_decl`: one pseudo for the whole function against a short-lived pseudo per block.
- `v[1] = -v[1];` after a store to `v[1]`, written `{ f32 *r = v; r[1] = -v[1]; }` with the neighbouring element's
  store first: 6145 -> 5965 / 3690 -> 3485 (-180). New family `negation_store_through_alias`: through one name the
  compiler folds the store and the negation into one store; through two it keeps both, as the target does.
- A float local computed ahead of a byte store in the same arm: already `statement_slide_far` (6105 -> 5965 /
  3625 -> 3485). No new family.
- A local holding `x & 0xFF` set before the loop, written inline: already `preheader_local_inline` (6185 -> 5980 /
  3695 -> 3500; the other 15 are a declaration order). No new family.

Failed experiments that would otherwise be repeated: none of the 10,000 children of any reverted source came within
the edit before the new families, whatever their family (`adjacent_array_store_order` and `address_then_fence` only
reproduce the reverted source), so the five were built rather than extended.

What is controlled evidence and what is one function: every number above is one function, one compiler and the app's
own judge; the families are exact on the shapes the unit tests in decomp-repair state, and their children are only
proposals.
