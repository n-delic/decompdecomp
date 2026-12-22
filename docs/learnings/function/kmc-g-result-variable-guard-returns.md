---
title: KMC -g, a result variable as a guard return and one tail return
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 74-instruction N64 object initialiser, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile the matched
neighbours use; under `-O2` alone the epilogue differs). The saved best set `s32 r = 2;`, then `r = 0;` before and
inside a nested `if` of a whole-body `if (p->model != 0)`, and returned `r`: 115.

Exact in two edits (app's judge, 0): `if (p->model == 0) { return 2; } ...; return 0;`, and the two stores
`p->draw = f;` / `p->child = obj;` in the other order. The app's saved source instead keeps
`do { } while (0)` around an inner `if` for the same register weight; the store order makes it unnecessary.

Failed experiments:
- `if (c) { ...; return 0; } return 2;` keeps a `bnel` where the target has `bne` with `move $v0,$zero` in the slot.
  The `else { return 2; }` or guard form gives `bne`.
- The guard form alone is 125 (the parameter and the new object swap `$s1`/`$s2`); a pointer local for `p + 0x24`,
  compound `|=`, an integer-typed object and `if ((obj = alloc()) != NULL)` leave it unchanged.

Library: decomp-repair rule `result_variable_guard_returns` (#4476) then `independent_statement_swap`;
`prove_chain.py --families result_variable_guard_returns,independent_statement_swap --combine 8` reaches 0 from the
saved best. One function.
