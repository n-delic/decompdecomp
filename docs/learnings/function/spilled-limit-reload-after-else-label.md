---
title: A spilled value reloaded after an else label, not inherited from its store (player movement 100 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The 1,453-instruction N64 player-movement function of `held-timer-pointer-prefix.md` (SN64 GCC 2.7.2,
`-G0 -mips3 -O2 -mgas -meb -mhard-float`), saved best 100 with one row left. A turn limit is a pseudo that global.c
leaves on the stack (slot `0x4c($sp)`; `$t1` is the function's only spill register). After a call the function stores
`turnLimit = 0x80` (`li $t1, 0x80; sw $t1, 0x4c($sp)`) and then, in each arm of `if (diff > 0x800)`, clamps the angle
step with `if (diff > turnLimit) diff = turnLimit;`. The target reloads the limit (`lw $t1, 0x4c($sp)`) before both
arms' compares. Our build reloaded it only in the second arm: in the first, the compare used `$t1` still holding the
stored value.

The rule, read from reload1.c (`reload_as_needed`, `choose_reload_regs`): an output reload of a spilled pseudo records
the spill register as holding it (`reg_last_reload_reg`), and a later input reload of the same pseudo inherits that
register instead of loading, until a CODE_LABEL (or a call, for a call-used register, or another store to the register)
clears the record. Conditional jumps do not clear it. The second arm starts at a label, so it always reloads; the first
arm reloads only if a label sits between the store and its compare when reload runs. Jump2 and reorg, which run later,
can remove that label, so the final code can show no label at all.

The source change, and the measured result before and after (scores, the judge used):

The saved best wrote m2c's default copy above the guard:
`t = p->targetAngle; if (diff <= 0x600) { clamp; p->angle = ...; t = p->angle; }`. Written as the inverted
`if`/`else`, `if (diff > 0x600) { t = p->targetAngle; } else { clamp; ...; t = p->angle; }`, the `else` arm starts with
a label, so reload loads the limit again. Reorg then turns the branch around the then-arm's jump into
`beqz ..., join` with `t = p->targetAngle` in its delay slot and the label disappears, exactly the target. Fast judge
(the app's judge) and `setup.py try`: 100 -> 0, recorded matched. Writing both arms that way also scores 0; only the
second arm scores 100.

The library already had the rewrite: decomp-repair `default_expression_into_then` (module `default_else_repairs`)
proposes this child, and `prove_chain.py --families all` on the saved best reaches 0 in its first step (274 of 3,588
children scored). The earlier agents never ran the library on the 100 source; no Deep Permuter run had seen it either.
`--families default_into_else,default_expression_into_else` alone misses it: the child that matches is the `_into_then`
one, which inverts the test.

Failed experiments that would otherwise be repeated:

- `while (diff > turnLimit) diff = turnLimit;`, the clamp in a `do { } while (0)`, `diff = turnLimit` in place of the
  literal `0x80`: 100 (no label survives to reload). A ternary clamp: 910. `t = p->targetAngle;` once above the outer
  `if`: 590. `goto` to a join after `t = p->angle`: 300. `volatile s32 turnLimit`: 928.
- Earlier sessions (see `held-timer-pointer-prefix.md`): moving the assignment above or below the call, declaration
  order and the compare's spelling had no effect. Those change nothing reload sees: the first scheduler sinks a
  constant set below the call anyway.

What is controlled evidence and what is one function:

One function. The inheritance rule is read from the compiler source (reload1.c, SN64's 2.7.2 tree); that a label is
what the target had is inferred from the match, not from a dump of the original. Reading for later cases: a single
missing `lw` of a spilled pseudo right after a store to it means a label stood between them before reload; look for an
`if` whose then-arm only copies a default (or a `goto` join) that the source should write as an `else`.
