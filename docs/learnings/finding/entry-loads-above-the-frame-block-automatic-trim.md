---
title: entry loads above the frame block automatic trim
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game built with SN GCC 2.8.1 had a 64-instruction timer routine whose extent started three words early
(`addiu $a0,$zero,4; lbu $v1,0x6e($s0); addiu $v0,$zero,1`, leftovers after the previous function's `jr $ra`). The
real entry, which an update loop points at (`func + 0xC`), opens with two global loads the scheduler hoisted above
the prologue: `lui $v0; lw $v0; lui $v1; lw $v1; addiu $sp,$sp,-0x18; sw $ra,...`. The automatic start rule
(app/entry_fixes.py, the gateway's entry_fixes.rs; see automatic-boundary-fixes.md) wanted an entry's frame to open
at its first word, so the fix stayed a suggestion and five agents released the function over a week waiting for a
person to approve the trim. `split_function` refuses the cut (nothing before it returns), so no agent could act.

The source change, and the measured result before and after (scores, the judge used):

The start rule now also accepts a framed entry whose `addiu $sp,-N` comes after up to four words that only load or
build values into temporaries (`lw`/`lbu`..., `lui`, `addiu`/`ori` off a register other than `$sp`; no store, no
transfer, no saved register, `$ra` or `$sp` written), only when other code points at that entry. On the project's
data, `decide` (Python and Rust, identical) now settles the routine as an automatic `trim_start` to the pointed
entry. The body's C under the profile above already scored exact apart from the three stray words (judged 300 =
those words, trial kept by the app).

Failed experiments that would otherwise be repeated:

`split_function` at the real entry: refused ("would run on into the new function"). A whole-extent C source can
never match: the stray words read `$s0` before any write.

What is controlled evidence and what is one function:

Controlled: the new rule, run over 158,552 matched functions of every project in a development home (read as if
unmatched), adds no fix to any of them. One function: the routine that motivated it. A start whose stray branch
has the real entry as its delay slot (a 20-instruction function in the same game) is still left for review: with no
pointer at the entry nothing says the delay slot is an entry.
