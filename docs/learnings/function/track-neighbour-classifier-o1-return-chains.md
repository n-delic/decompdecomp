---
title: a frameless 1,612-instruction neighbour classifier under -O1 (return chains, split bounds test, widened byte parameter)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
---

What the function looked like: a track editor's leaf classifier (no frame, no calls) taking a signed glyph code,
finding the two neighbouring board cells the glyph connects, looking up their track points in two 24x24 tables and
returning an angle (0, 0x3C or 0x78) from a long decision tree over the glyph's and the neighbours' code ranges.
Every range test is `(u8)(g - K) < N`; equality tests sign-extend (`sll; sra`). The saved best (80915 under -O2)
was an m2c draft full of scaffolding. Its neighbours are -O1, and so is this function: a plain rewrite from the
assembly scored 19815 under -O1 at once.

The source changes, in order, each measured with the app's judge under -O1 (`fast_judge --replace-flags`):

1. 2D board arrays as flat `u16 trackCellObjIds[]` / `u8 trackPointIndexByCell[]` indexed `y * 24 + x` (one index
   pseudo shared by both reads): 19785 -> 12995.
2. `return c ? 0x78 : 0x3C;` as `{ if (c) return 0x78; return 0x3C; }`: the conditional expression is a
   store-flag set into a temporary, the target's arms branch to two returns: 12995 -> 6005. (`? 0x3C : 0` stays a
   conditional expression: that is the target's `negu; andi 0x3C` tail.)
3. The last section's `if (!b) return 0; ...` written as `if (b) { ... } return 0;` so the function ends with
   `return 0` (decomp-repair `guard_inversion` already does this): 4555 -> 3235.
4. `if (!a) return 0; return b ? 0x3C : 0;` as `if (a && b) return 0x3C; return 0;` (`guard_conjunct_return`):
   3235 -> 2075.
5. Sibling `if (angles == ...) { ...; return 0; }` blocks followed by `return 0;` joined into one `else if` chain whose
   arms drop the trailing `return 0;` (`return_tail_else_chain`): the arms then exit through the function's last
   block and reorg takes its `move $v0, $zero` into their delay slots: 2075 -> 690.
6. The bounds-checked lookup `if (x < 0 || x >= 24 || y < 0 || y >= 24 || cell[i] == 0xFFFF) p = d; else p = t[i];`
   as `if (x < 0 || x >= 24 || y < 0 || y >= 24) p = d; else if (cell[i] != 0xFFFF) p = t[i]; else p = d;`
   (`disjunct_tail_else_if`): the copied arm's label ends cse's block, so the index re-extends `y` instead of reusing
   the test's `sra`, and the variables get the target's registers: 690 -> 110 (150 with `y * 24 + x` written first).
7. The `s8` parameter, which the body adjusts (`g -= 0x2E`), declared `s32` with its equality tests cast `(s8)g == K`
   (`assigned_char_param_widen`): an assigned narrow parameter gets a second pseudo and cse rewrites the
   subtraction's operand to the incoming promoted register, keeping `$a0` live so the first neighbour's x could not
   take it: 110 -> 0. A `s16` parameter copied to an `s8` local also gave 0.

Failed experiments that would otherwise be repeated: `&&` or negated-`||` bounds tests, a `goto` fallback, an inline
`getCellPoint(s8 x, s8 y)` helper (4555-690 depending on the rest; its parameters share the test's extension),
nested inline bounds helpers (materialise a boolean: 3110-4820), K&R parameters, `u8` coordinates, other
spellings of the -0x2E adjustment (ternary, `else`, `g = g - K`): all unchanged or worse.

What is controlled evidence and what is one function: one function, every step measured with the app's judge and
the final source exact in the app under the per-function `-O1` profile (compiler trial + suggest). The library had
no form of steps 4-7 (prove_chain from the states before 5 and 6 judged 400 children each without an improvement);
decomp-repair `return_chain_repairs` adds them.
