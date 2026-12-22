---
title: a halfword loaded through a global's address in a call's delay slot, into a dead register, is a discarded volatile read (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 9-instruction N64 menu handler, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged):
`addiu $sp, -0x18; lui $v0, %hi(G); addiu $v0, $v0, %lo(G); sw $ra; jal f; lhu $v0, 0x0($v0); lw $ra; jr $ra; addiu $sp`.
The address is built in `$v0`, never stored, and the `lhu` in the `jal`'s delay slot loads into the same `$v0`, which
nothing reads (the function is `void`, and `f` overwrites `$v0`). The saved best, a draft adapted from two other games'
twins, read the load as a field store: `M2C_FIELD(arg0, M2C_UNK **, 136) = &G;` (200: `sw $v0, 0x88($a0)` for `lhu`).

The source change, and the measured result before and after (scores, the judge used):

`(void)*(volatile unsigned short *)&G; f();` with a `void (void)` signature (the one caller passes nothing): 200 -> 0
in `fast_judge.py` and in the app's `compile_and_diff`. The body is the matched same-game neighbour's, whose target is
byte-identical. Keeping m2c's unused `void *arg0` parameter is also 0: only the statement matters. The cast form is
what builds the address first; a read of an extern declared `volatile` is `lhu $v0, %lo(G)($v0)`, and a plain read is
dropped. The load's width gives the cast's type (`lhu` unsigned short, `lbu` unsigned char, `lw` int).

decomp-repair rule `discarded_symbol_volatile_read` (rules/discarded_symbol_volatile_read.json, PR #4109) offers that
child from the saved best when the target builds the symbol's address, never stores or copies that register, and
loads through it into the same register.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` on the saved best (library 0.6.716) and `decomprepair propose` with library 0.6.1125
(372 families) had no child better than 200: none removes the misread store.

What is controlled evidence and what is one function:

One function, and its byte-identical twin matched with the same C. The app never tried that twin's matched C here in the
three hours after it matched, though both have one twin key (repair request 1797905687-f7bf: `Twins.after_match` drops
a batch that fails and does not retry it).
