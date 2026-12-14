---
title: A delay loop's guards that repeat their loop tests are plain while loops
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 16-instruction delay loop in an N64 bowling game, `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`: for each of `n` steps it reads a volatile counter global and spins until the counter changes.
The target tests the counter once per wait (`lw $v1; lw $v0; bne $v1,$v0`, then an inner `lw $v0; beq $v1,$v0`
loop with its own `lui $a1`) and keeps the countdown in `$a0` with `move $v0,$a0` before `blez`/`bgtz`.

The source change, and the measured result before and after (scores, the judge used):

The saved best was m2c's rotated shapes (275, `fast_judge`, the app's judge-worker):

```c
if (arg0 > 0) { i = arg0 - 1; do { v = D; if (v == D) { while (D == v) {} } } while (i-- > 0); }
```

- the wait's guard dropped, `while (D == v) {}`: 115; with the guard's operand order, `while (v == D) {}`: 105;
- then the countdown as `while (arg0-- > 0) { ... }`, with `i` gone: 0 (confirmed by the app's compile_and_diff).
- The countdown alone, with the guarded wait kept: 300; with the guarded wait as `do {} while`: 410 or 120.

The guard over the wait is an extra read of the volatile global and a test block of its own; `while` is what
GCC rotates into exactly the target's `bne` entry test plus `beq` loop. decomp-repair `guarded_loop_while_collapse`
offers both collapses as one child (each order of the wait's operands) and each alone; no existing family produced
either (prove_chain from the saved best stopped at 225 with `loop_else_break`).

Failed experiments that would otherwise be repeated:

`if (v == D) { do {} while (v == D); }` (410) and `if (D == v) { do {} while (v == D); }` (120): a hand-rotated
wait is not the same RTL as the `while` GCC rotates itself.

What is controlled evidence and what is one function:

One function; the scores are the app's judge-worker and the final 0 the app's own verdict.
