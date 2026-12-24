---
title: A range-case goto ladder and two word cursors are a switch and two subscripts (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags: a 116-instruction text menu that walks a
word table from index 1, draws an entry and the one before it decides its colour. The target picks the colour with
`beq` on one value, then three `sltiu` (a `switch` with one case, one case range and a default), and sets up its two
pointers as `addiu s1, v0, 4` and a move of `v0`. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`; the machine draft
was under `-O2` without `-g`.

The source change, and the measured result before and after (scores, the judge used): the draft's goto ladder became
`switch (i) { case A: case C ... B - 1: ...; break; default: ...; break; }` with the call written in each arm, its two
`char *` cursors became `table[i]` and `table[i - 1]`, the three-part `&&` test became nested ifs, the float temporary
stored after the arms became a store in each arm, and the vector the first call fills was given 3 words. Draft 5004
under `-g`, then 0 (the app's judge).

Failed experiments that would otherwise be repeated: with two separate arms that call the same thing (one per case
label) the score was 905; hand cursors stepped in the loop scored 2516; the goto ladder kept with everything else exact
scored 1617. `switch_arm_tail_calls` writes the call twice for stacked case labels (queued for a builder).

What is controlled evidence and what is one function: each of the ladder, cursor and temporary forms was put back alone
on the exact source and judged. One function. The rules `range_case_goto_ladder_switch` and
`paired_word_cursor_subscripts` (decomp-repair 5251) cover the first two steps.
