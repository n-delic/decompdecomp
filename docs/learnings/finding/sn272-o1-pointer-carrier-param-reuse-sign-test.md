---
title: SN GCC 2.7.2 -O1 small poly helpers: index carried in the pointer, a byte holder that is the parameter, s8 sign tests
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Five 12-25 instruction helpers from a freshly split region of an N64 racing game, all `sn-n64-272-0001 -G0 -mips3 -O1
-mgas -meb -mhard-float` (the range's own profile; no trial needed): two poly-flag setters indexing a 0x24-byte record by
an `s16` slot start, two range predicates with three return paths, an angle wrap (`+= 72` / `-= 72`), and a
three-byte compare.

The source change, and the measured result before and after (scores, the judge used, `fast_judge.py` = the app's judge):

- Poly-flag setters (15 -> 0, and the sibling exact first try): `lh $a1; sll $v0,$a1,3; ...; addu $a1,$v0,$v1` keeps
  the index and the record pointer in one register. `PolyVert *v = &rows[starts[list][0]];` and an `s32` index local
  left three register rows; `v = (PolyVert *)(s32)starts[list][0]; v = &rows[(s32)v];` matched. decomp-repair
  `pointer_index_carrier` now offers the typed element form (PR #2805).
- Range predicates (620/760 -> 0): the return-1 block sits after the first arm and the second arm jumps back to it;
  write `if (..) { if (..) goto no; ok: return 1; } if (..) goto ok; no: return 0;`. The library's `shared_return`
  reaches 0 from the plain C form (`return 0`/`return 1` in each arm) in two steps; from m2c's `goto block_2` draft
  it stalls at 300 (branch_polarity, then shared_return).
- Angle wrap (400 -> 0): `if (arg1 & 0x80)` on an `s8` parameter is `andi`; the target's `bgez` on the shifted byte is
  `if (arg1 < 0)`. `byte_sign_test` only looked at locals; it now covers `s8` parameters (PR below).
- Three-byte compare (345 -> 5): `move $a2,$a0; lbu $a0,6($a2)`. global.c's `prune_preferences` makes a pseudo avoid a
  register a conflicting lower-priority pseudo prefers (`regs_someone_prefers`), so a byte local never takes `$a0`
  while the pointer parameter prefers it (125). With the parameter itself as the byte holder (`s32 f(s32 x, u8 *b) {
  u8 *a; a = (u8 *)x; x = a[6]; ...`) it keeps the preference: 5. decomp-repair `pointer_param_scalar_reuse` (#2807).

Failed experiments that would otherwise be repeated:

- Three-byte compare, last row (the first `lbu` reads through `$a0` instead of the copy in `$a2`): cse keeps the
  parameter pseudo canonical because the pointer copy's last use is inside the same extended basic block
  (`make_regs_eqv`); a `do { } while (0)` after the copy ends the cse block but then combine folds the incoming copy
  and the byte holder loses `$a0` (125). `(u8 *)(x + 0)`, declaration orders, `u8` holders: all 5 or worse.

What is controlled evidence and what is one function:

Each rewrite is one function (the setter's sibling confirms the carrier form). The allocation readings come from
global.c and cse.c in the SN 2.7.2 source; they are hypotheses the judge confirmed only on these functions.
