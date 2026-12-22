---
title: A pointer walk's step belongs in the for header for beql to take it (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction recursive cell search with two walks over arrays of link pointers, each calling itself inside
`if (node->stamp != stamp)`. Flags `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the saved best had no `-g`). The target has
`beql ..; addiu $s0, $s0, 4` over the call, `bnez $v0, end; addiu $s0, $s0, 4` after it, and ends `jr $ra; nop`.

The source change, and the measured result before and after (scores, the judge used):

`while (p < end) { ...; p++; }` written as `for (; p < end; p++) { ... }`, both walks. The app's judge: 780 (`-O2`),
800 with `-g` alone, 400 with `-g` and either walk, 0 with `-g` and both. The `while` leaves `beq` and a `nop` in the
`bnez` slot. Rule `cursor_while_tail_step_for` in decomp-repair.

Failed experiments that would otherwise be repeated:

SN GCC 2.7.2 (`-0001`, `-0004`, `-0006`, `-mips2`/`-mips3`) scored 1920 and worse.

What is controlled evidence and what is one function:

All of it is one function.
