---
title: A wrap-around table search's per-flag clamps as ?: bounds, and its two-row table typed and subscripted at each use (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 78-instruction N64 leaf (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile, unchanged). It
picks one of two 21-word rows of a table by a flag (`t0 = i < 21`, then `sll/addu/sll/addu/sll` for `t0 * 84`), reads the
row at `i % 21` (the `0x30C30C31` multiply), returns early when the entry is set and the count is 0, and otherwise steps
`i` by a delta `n` times, wrapping it into the flag's range and repeating until the entry is set. The target tests the
flag twice in the loop body, once per clamp (`bnez $t0` before the low clamp, `beqz $t0` before the high one, each clamp a
`bnel`/`beql` with its update in the slot), and has the table's `lui/addiu` scheduled before the row product.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge), confirmed in the app with `compile_and_diff`.

- Saved best 2570 (a row pointer `(s32 *)(D + t0 * 0x54)` over `extern char D[]`, `if (!(A && B)) { ... }`, one
  `if (t0) { both clamps } else { both clamps }`).
- Rewritten from the target with an early `return`, separate `if`s per clamp and the row pointer: 2000.
- Each clamp as one `if` whose bound is a `?:` on the flag, `if (i < (t0 ? 0 : 21)) i += 21; if (i >= (t0 ? 21 : 42)) i -= 21;`: 635.
  Nested `if (t0) { if (i < 0) ... } else { if (i < 21) ... }` per clamp scored 1350; `if (t0 ? i < 0 : i < 21)` 1290.
- The table declared `extern s32 D[2][21]` and read `D[t0][i % 21]` at each use, no row pointer local: 0. The row pointer
  read in the loop only gave 120 (the address after the product), with the row pointer everywhere 635 (a `move $t2, $t1`
  copy and the constant not reloaded per outer iteration).

From the saved best the library chain is branch_orientation, guard_tail_return_hoist, run_weight_scope (1270), then the
new rule `flag_arm_clamps_ternary_bounds` (decomp-repair #4348, 1040), the table typed with its row pointer inlined (on
the repair list, 1797943237-5e63: the retype alone is 1040 and `row_pointer_inline` fires only on the typed form, 410
together), and `ternary_orientation_flip` (0): the high clamp's `?:` must read `(t0 != 0) ? 21 : 42`.

Failed experiments that would otherwise be repeated:

- Keeping `extern char D[]` and inlining the byte expression at each use, `((s32 *)(D + t0 * 0x54))[i % 21]`: 3022.
- An in-body cast `((s32 (*)[21]) D)[t0][i % 21]`: 2617. Only the typed declaration gives the target's addressing.
- Outer loop as a goto loop or `if (n < N) { do ... while }`: 300 to 1360, worse than the plain `for`.

What is controlled evidence and what is one function:

One function. The orientation of the low clamp's `?:` made no difference here; the high clamp's did.
