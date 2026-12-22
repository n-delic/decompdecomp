---
title: IDO -O1: a wrap-around loop's tail written if (!found) { ... } else goto loop; keeps the test's pointer register
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 300-instruction N64 menu handler (ido-7.1 -g3 -O1 -mips1, its neighbours' profile; the function sat on -O2 -mips2) with
two wrap-around selection loops: step a byte index, wrap it, and loop while the option it names is taken. The target
closes each loop with `bnez $t7, loop; nop` and the first store after it uses the register the test loaded the record
pointer into (`sh $zero, 0xCA8($t3)`); every C loop form reloaded it (`lw $t5, 0x24($sp)`, with the next constant's
`addiu` pulled into the load's slot), about 90 register rows in all.

The source change, and the measured result before and after (scores, the judge used):

- `if (c != 0) { goto L; } S` (m2c's form; S the five statements up to the block's end) in both loops: 1050.
- `if (c == 0) { S } else { goto L; }` in both: **0** (`fast_judge`, then matched in the app with `suggest`). One loop
  alone: 545 and 775. ugen continues its register contents into the fall-through of a forward test (an `if` arm) but
  drops them after a conditional `goto` or a do-while's back branch; with S in the arm, the back branch is the `else`.
- The rest of the match: the `symbol+4` arguments (`%hi(gMenuOptionStates+0x4)`) are the address names the old import
  used (`D_8009470C`, `D_80094704`), and an s16 store to `func_801BB828_code_801AF8BC+0x18` is a member of a record
  declared over that symbol (`&arr[4]`, `arr + 4` and a cast sum all compile to `lui; addiu; addiu 4` at -O1).

Failed experiments that would otherwise be repeated:

`do { } while (c);`, `do { } while (D[i]);`, `for (;;) { ..; if (!c) break; }`, `if (c) goto L;` on the same line as the
next statement: all 1050, the same instructions. The library's families found nothing from 1050 (`prove_chain --families
all`, 400 children).

What is controlled evidence and what is one function:

One function, two loops; the register rule was checked with a three-function snippet (an `if` arm keeps the pointer, the
code after a `goto` loop or a do-while reloads it). decomp-repair rule `ido_loop_exit_else_goto` (#4363) writes it.
