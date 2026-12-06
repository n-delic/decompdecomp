---
title: A counted do-while that steps early, written as the for loop, leaves the guard's delay slot empty
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 79-instruction N64 gather-and-sort (SN GCC 2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`). Its first loop
walks eight 24-byte script slots and copies those whose active byte is set and whose id equals the argument into a
stack scratch array. The saved best (100) was m2c's form: `do { i = 0; } while (0);` then
`do { t = (i * 3) * 8; i += 1; do { if (active[t] != 0 && id[t] == arg0) { ...; n += 1; } } while (0); } while (lt(i, 8));`
(`lt` an inline `return a < b;`). The only difference: the target has `bne $v0, $a0; nop` at the id guard, where the
`do` form had `reorg.c` steal the next block's `sll $v1, $t2, 1` into that slot.

The source change, and the measured result before and after (scores, the judge used):

`for (i = 0; i < 8; i++) { t = (i * 3) * 8; { if (...) { ... } } }`: the step moved from right after its last read to
the loop's step, and the one-shot fence around the `if` opened. 100 -> 0 (fast_judge, confirmed by the app's
`compile_and_diff`). Each edit alone is worse: the `for` loop with the fence kept 415, the fence opened in the `do`
form 210, the `for` loop keeping the early step (`for (i = 0; i < 8; )`) 100, and a top-tested `while` 580.

decomp-repair `early_step_do_while_for` emits both edits as one child (and the `for` loop alone as another).

Why the `for` layout stops the steal is a hypothesis, not traced pass by pass: `fill_eager_delay_slots` takes the
fallthrough's insn only when it owns that thread (`own_thread_p`: no label before its first active insn) and the insn
sets nothing live at the branch target (`mark_target_live_regs`); the `for` loop's expansion (exit test at the top,
rotated by `jump.c`, a continue label for the step) changes the labels and loop notes around the guards that both
tests read.

Failed experiments that would otherwise be repeated:

Earlier agents' notes on this function: nested `if`s, one `continue`, `break`, inverted guards and explicit two-skip
`goto`s tied 100 or went to 210; volatile id or counter reads 500-2447; a preserved label (static `&&label`
initializer) before the store stopped the steal but reorg then filled the slot from the taken edge (375); other SN
2.7.2 builds and KMC were worse; `-fno-delayed-branch` 1765.

What is controlled evidence and what is one function:

One function. The four single-edit scores above are controlled (same source otherwise, same judge).
