---
title: IDO -O1 rotates a while loop; for (;;) with a head break keeps the test at the top
kind: finding
compiler: ido-5.3 / ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Five functions of an N64 racing game's menu and HUD overlays (944 to 1081 instructions), all written fresh from the
assembly under the profiles above (load-delay nops mean -mips1, every local in a stack home means -O1, -g3 keeps the
code generator's order). They draw lists of 44-byte HUD text blocks until one has no text.

The source change, and the measured result before and after (scores, the judge used):

- A sentinel walk whose target tests at the loop's head and goes back with an unconditional branch storing the step
  in its delay slot (`lw; beqz exit; ...; jal; lh k; addiu 1; b head; sh k`) is
  `for (;;) { if (D[k].text == 0) break; draw(&D[k]); k++; }`. Written `while (D[k].text != 0) { ...; k++; }` IDO -O1
  rotates it: a test before the loop, the body, the test again at the foot with `bnez` back. A 978-instruction menu
  slide-in with five such loops: 7682 -> 2 (fast_judge, ido-7.1); a 1067-instruction HUD routine: its only
  difference. A `goto` loop (9077) and `draw(&D[k++])` (7917) are worse. Now the decomp-repair
  rule `ido_while_step_tail_for_break` (RetroReversing/decomp-repair#4432).
- IDO keeps some tests of an `&&` chain whose `if` body is empty: five terms keep three `beqz` tests (four keep two,
  three keep one). The target's three dead byte tests before a store were `if (a[0] && a[1] && a[2] && a[3] && m->f) {}`.
- In a 999-instruction texture loader (ido-5.3) the second read of a parameter's field reloaded the parameter from its
  home only when the first mask loop sat in its own block, `do { n = tex->w - 1; while (n != 0) { n >>= 1; m++; } } while (0);`
  (3615 -> 0); without it IDO reuses the register that held the pointer. ido-7.1 schedules this function differently
  (6455).
- A float stored to an unsigned halfword field gives the long `cfc1/ctc1`, `cvt.w.s`, `0x4F000000` sequence; declare
  the field `u16`.

Failed experiments that would otherwise be repeated:

- Pool doubles that IDO loads low half first (`lui; lwc1 $f6, %lo(D+4); ...; lwc1 $f7, %lo(D)`) as literals: the
  judge placed the function's `.rodata` four bytes off ("`.rodata+0x0 is used for two different ROM addresses`", 1200
  with every value right). Declared as the game's own data, `extern const f64 D_801595A0;` and so on, read by the same
  instructions: byte-identical. The values come from the ROM's bytes at those addresses (the judge's data messages are
  per word and name the address by a neighbouring symbol here).
- Placeholder literals must differ from each other (1.11, 1.22, ...) and must not be ones IDO builds inline (1.0,
  2.0, 3.5 have a zero low word and become `lui; mtc1` pairs, not pool loads).

What is controlled evidence and what is one function:

The `while` rotation and the `for (;;)` head test are controlled (the same loop body under both spellings, both
compilers, six loops in two functions). The empty-`&&` count and the `do { } while (0)` reload are one function each.
