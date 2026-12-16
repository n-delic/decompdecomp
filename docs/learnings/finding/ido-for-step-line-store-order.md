---
title: IDO -O1: a for loop's step on the header line decides the loop's store order and delay slot
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 288-instruction N64 video setup (IDO 5.3, the flags above; IDO 7.1 scores the same) that clears the frame buffer
with a pointer and a count kept on the stack (`sw $t9, 0x18($sp)`, `multu`, `sw $t2, 0x1C($sp)`, `beqz $t2`), then
the loop:

```
lw $t3, 0x18($sp); nop; sh $zero, ($t3)
lw $t6, 0x1C($sp); lw $t4, 0x18($sp)
addiu $t7, $t6, -1; addiu $t5, $t4, 2
sw $t7, 0x1C($sp); bnez $t7, loop; sw $t5, 0x18($sp)
```

The saved best (15, after about 100 attempts by six agents) was m2c's guarded `do { *(p++) = 0; } while ((--n) != 0);`
with `s16 *p; s32 n;`. Its only rows were the two slots swapped; with the declarations swapped (20) the slots were
right but the count's store sat in the delay slot and the pointer's before the branch.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker), the match confirmed by the app's `compile_and_diff`:

| source | score |
| --- | --- |
| saved best (`s16 *p; s32 n;`, guarded do-while) | 15 |
| declarations swapped (`s32 n; s16 *p;`) | 20 |
| `for (; n != 0; n--)` with the body on its own lines, saved best's declarations | 7 |
| the same `for` with the declarations swapped | **0** |
| the same `for` written on one line, `{ *(p++) = 0; }` beside the header | 20 |

Why, measured on the assembly (hypothesis about as1, which has no source to read): `cc -S` shows that every loop shape
here gives ugen the same instructions in the same order (`lw p; sh; lw p; addu; sw p; lw n; addu; sw n; bne`, with
the same registers). The only difference in the multi-line `for` is a `.loc` that goes back to the header's line for
the step, after the body's later line. Editing the `.s` by hand and assembling it with IDO's `cc -c`: a `.loc 2 1`
between the pointer's store and the count's load gives the target's order; `.loc 2 41` or `.loc 2 99` there (a line
that goes forward) gives the do-while's. So as1 schedules a block differently where the line number decreases. No
permutation of the eight instructions (all 600 that keep their dependences) gives the target in one block without
that line change.

decomp-repair `ido_countdown_for_lines` writes m2c's guarded count-down do-while as the `for` with its body on lines
of its own (and splits a one-line `for` with a step the same way); `spill_declaration_order` then reaches 0 from it
(`prove_chain`: 7 -> 0 in one step). From the saved best `prove_chain --families all` found nothing before it (697
children, none better than 15).

Failed experiments that would otherwise be repeated:

Earlier agents: declaration order alone (20), `u32` count (15), `u16`/`s32` pointer (43, 365), a goto loop (43),
`do { } while (0)` padding (15). This session, all equal to the do-while: `while (--n)`, `(n = n - 1) != 0`,
`n -= 1`, `*p = 0; p++;`, `p += 1`, comma forms in the test, `continue`, `while (1) { ...; if (--n == 0) break; }`,
goto loops, struct and `volatile` locals, `register` locals (they move to `$s` registers), `-g3`, `-mips2`,
`-Wab,...`; `while (n--)` adds a `$s0` copy; `for (; n != 0; n--, p++) *p = 0;` evaluates the count first (its
registers swap with the pointer's, 392).

What is controlled evidence and what is one function:

The line-number effect is controlled at the assembly level (one `.loc` changed in the same `.s`, the rest identical);
the C shapes are one function.
