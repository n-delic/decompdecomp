---
title: A void function's tail if as a guard return, and a pointer global read as its own first element
kind: function
compiler: IDO 7.1 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

A 190-instruction N64 sprite-fade handler (IDO 7.1 `-g3 -O1 -mips1 -G 0`): a frame counter, a colour from it, then a tail
block run only once the counter passes 0xFF that stores one byte through four pointer globals and calls the sprite setters.
The saved best was fitted to `-O2 -mips2` (7362); a plain rewrite at `-g3 -O1 -mips1` scored 2345.

- The tail `if (*state >= 0xFF) { ... }` written as the guard `if (*state < 0xFF) { return; }` and the body after it:
  2345 -> 1905. The label after the `return` makes ugen reload the pointer and the counter in the body (`lw $t3, 0x5C($sp);
  lw $t5, 0($t3)`), as the target does; the fall-through of `if (c) {` keeps the test's load. decomp-repair rule
  `ido_void_tail_guard_return` (#4351).
- `D->x1A = v;` for `extern T *D;` where the target builds the address first (`lui; addiu %lo(D); lw $p, 0($r)`):
  `(&D)[0]->x1A`, or `extern T *D[];` read as `D[0]`; IDO folds `%lo(D)` into the load for the plain scalar. 2345 -> 735
  alone, both together 0. decomp-repair rule `ido_pointer_global_zero_element` (#4351).

Failed: none worth repeating; the profile (`-g3 -O1 -mips1`, from the load-delay nops) came first.

App's judge (fast_judge), one function; both rules checked on the C before and after with the library binary.
