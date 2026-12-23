---
title: gba do-while rotated around break, and a flag byte local reused for a later byte
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 96-instruction leaf that walks 4-byte records in a `do { } while` and leaves early from two places; its saved best
was a raw draft at 1640 that no library chain improved. Judge: the app's, exact at 0.

The source change, with the measured scores:

- A typed rewrite whose loop left with `break` judged 2876 (or 6685): the loop came out entered by a `b` to its test,
  with a literal pool after it. The same exits as `goto` to a label after the loop judged 660 against it
  (decomp-repair `do_while_break_goto_exit`). The target's loop is `ldrb; cmp; beq` before the body and `bne` after it.
- A width test's difference in a local of its own, computed before the comparisons (`subs` ahead of `cmp`).
- The high callee-saved registers (`r8`, `ip`) swapped until `do { } while (0)` went round the shifted parameter, one
  of the two stores and the return: these are loop-weight scaffolding, not the game's shape.
- The last two register rows (`ldrb r3` against `ldrb r1`): the `u8` flags local takes the later record byte in the
  first arm (`flags = p[4];`), which the flags are no longer needed after. 20 -> 0.

Failed: a `for` or `while` form of the loop; the arms' stores behind one shared label (the whole comparison tail
merged, which the target does not do); a `u32` flags local (891).

Controlled: only this one function.
