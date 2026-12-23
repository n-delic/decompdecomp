---
title: IDO as1 orders ties by source line, and a trailing continue gives a for loop's step and test a later line
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

- A 25-instruction N64 leaf that fills two RGB555 framebuffers with one colour, `for (i = 0; i < n; i++) { fb1[i] = c;
  fb2[i] = c; }` with `n = 320 * 240`. uopt strength-reduces both subscripts to pointers and tests the second one
  against a folded end address. The target's loop is `addiu $t2, 2; sh 0($t0); sltu; sh -2($t2); bnez; addiu $t0, 2`;
  ours had the `sltu` straight after the `addiu`, before the first `sh` (score 60 under ido-5.3; ido-7.1 225-285).

The mechanism, from running as0/as1 by hand on edited `cc -S` listings (`cc -S` writes ugen's output, before as1;
`cc -c FILE.s` adds `-noglobal` to as1, so call `as0` and `as1` with the flags `cc -v` shows for a C file instead):

- as1's scheduler breaks ties by `.loc` line. Of the 384 orders and line numbers tried for the loop's five listing
  instructions, the target came out exactly when the `bltu` (the loop test) has a later line than the first store.
- ugen gives a `for` loop's step and test the line of the `for` keyword, which is never after its body's. A `while`
  or `do` loop with the step written last gets the later line (the loop itself comes out right), but then uopt stops
  folding the end pointer (`li 76800; mulo; add` instead of one `lui/ori`), and a literal bound unrolls the loop.
- A `continue;` as the body's last statement, on its own line, makes the step block start with that line.

The source change, and the measured result before and after (scores, the app's judge):

| Source | Score |
|---|---|
| the loop on one line, the best layout of ~770 tried | 60 |
| conventional layout, one statement a line | 270 |
| conventional layout with `continue;` after the two stores | 0 |

The app's `compiler_experiments` trial with ido-5.3 was exact; `suggest` applied it for this function only.

Failed experiments that would otherwise be repeated:

- Statement and declaration order, types of `i`, `n` and the colour, extern arrays, `-mips1`, `-O3`, `-g3`; `while`
  and `do` loops (right loop, unfolded bound), `for (..; ..; ) { ..; i++; }` (the test keeps the `for`'s line),
  the `for` header split over lines (the stores take the later line: worse).

What is controlled evidence and what is one function:

- One function; the line-tie mechanism is controlled (hand-edited listings through as1). Whether the original had a
  `continue` cannot be read from the target; it is the one spelling found that gives the step a later line and keeps
  the `for`. decomp-repair rule `for_body_trailing_continue`.
