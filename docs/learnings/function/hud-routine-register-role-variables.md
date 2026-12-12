---
title: hud routine register role variables
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 1064-instruction N64 HUD routine: a switch on a selection value, several slide-in panels whose rows are clamped
and placed, a loop over five item badges read from a packed byte table (`u8 bytes[0x3E]` with colour rows of three and
frame/id pairs), a divide-by-ten counter written as a packed halfword, and a final loop of five pips. The function's
own compiler and flags (`sn-n64-272-0001`, `-G0 -mips3 -O2 -mgas -meb -mhard-float`); no profile change. Saved best
2973 (the m2c draft after earlier agents), judged 0 by the app at the end.

The source change, and the measured result before and after (scores, the judge used):

Each step judged with the standalone judge (`fast_judge.py`) and the improving ones submitted through the app
(`setup.py try`, the same score each time):

- 2973 -> 1901: m2c's many locals merged into the few the target's registers show (`alloc_roles.py` votes): one
  variable per callee-saved register role (`dy`/frame/half share one, `dx`/id/full another, the late `y` and `y` one),
  the parameter used only as the tick. The largest single step, and no family makes it.
- 1901 -> 806: `prove_chain.py` restricted to the families an earlier full run took (update_run_scope,
  statement_slide, entry_web_split, sibling_block_local_split, idle_arm_local_merge, equality_operand_swap,
  loop_guard_pointer_sink, relational_operand_mirror, dead_local_stage).
- 806 -> 782: the tick split from the variable that also carried the selection and the switch value.
- 782 -> 442: the switch, and the selection's clamp, each wrapped in a one-shot `do { } while (0);` (the loop depth
  raises the selection's priority so it takes `$s1`), a second `x` merged back into `x`, and the chain's triple
  `do { } while (0)` around `x += 0x14; a -= 3;` dropped.
- 442 -> 437: `sel == slot`, not `slot == sel` (the `bne` operand order).
- 437 -> 270: `s32 d = A - B; s32 tens = d / 10;` written as `tens = (A - B) / 10; ... ((A - B) - tens * 10) << 8`:
  the target subtracts twice (`subu` for the division, again for the remainder).
- 270 -> 245: the clamped alpha held in `t` (a local free there) instead of the `dy` variable, and the row offset
  summed as `y + 0xA + dy`.
- 245 -> 205: `s32 itemKind = item >> 4;` declared inside `if (item != 0) {`: the shift then sits in the branch's
  delay slot and takes the byte's own `$v0`.
- 205 -> 135: the `3` of `3 - a` in the pip loop held in a block local set before `a = sel;` (`k = 3; a = sel;`). A
  literal minuend is hoisted by loop.c and set after the preheader's copy; the target sets it before (`li $s6, 3`
  then `move $s0, $s1`), so the constant conflicts with `sel` and takes `$s6`.
- 135 -> 0: the green byte of a colour row read as `(tbl + rowByte)[1]` through `const u8 *tbl = D_80085AE4.bytes;`
  declared at the top of the function, red still `redGreen[0]` with `redGreen = D_80085AE4.bytes + rowByte`. The
  target computes `row + base` for red and `base + row` for green (`addu $v0, $v1, $t0` / `addu $v0, $t0, $v1`), the
  table's address rematerialised into `$t0` once: a function-scope pointer reaches the loop's block as a pseudo (cse
  stays inside extended basic blocks), gets no register and is reloaded as its constant.

Failed experiments that would otherwise be repeated:

- The colour row as `D_80085AE4.color[slot][k]` (2D array member): 1136, each byte addressed as `%lo(D_80085AE4+k)`.
- Green as `D_80085AE4.bytes[rowByte + 1]` or `(D_80085AE4.bytes + 1)[rowByte]`: 395, folds to `D_80085AE5`.
- Green through a pointer declared in the badge block (`const u8 *tbl = D_80085AE4.bytes;` there): 205, cse turns it
  back into the constant and shares red's sum. Only the function-scope declaration works.
- The pip loop's `a` as a giv written in the source (`3 - (sel - i * 3)`, `a = sel - i * 3` in the body): 1490-1795,
  `a` no longer lives across calls and every callee-saved role shifts by one.
- `slot`/`t` reused to hold the 3: 1200-1405 (their priorities change elsewhere). A fresh local is what works.
- Frame padding arrays: the frame difference closed by itself once the allocation matched.

What is controlled evidence and what is one function:

One function (verified: the app judged the final source 0). The last four steps are now decomp-repair families, each
checked to produce the step from the source before it: `pure_value_chain_inline` with initialized declarations
(decomp-repair #3093), `guarded_declaration_sink` (#3098), `loop_minuend_constant_local` and
`table_pointer_scope_read` (#3103). Merging locals by register role, splitting a reused parameter and the `do { } while (0)`
weighting are still found by hand.
