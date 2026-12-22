---
title: A 0xFFFFFFFF fill word and nops before the prologue, then a table index written i << 2 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: index_shift_spelling
---

What the function (or case) looked like and the exact compiler and flags:

An N64 save-slot reset routine (85 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) that clears four
per-slot byte tables in a loop and tests one byte of a 4-byte-stride table, `gMainThread + 0x20B`, per slot. Its
extent started four words early: `0xFFFFFFFF` (disassembled `sd $ra, -1($ra)`) and three `nop`s after the previous
function's `jr $ra; nop`, then the real prologue `addiu $sp, $sp, -0x28` on a 16-byte boundary. The saved best sat at
1050 for about 400 hours; the fill words alone were 400 of it, so no C could reach 0.

The source change, and the measured result before and after (scores, the judge used):

1. `propose_change(action="trim_start", end=<prologue>, apply=true)`, after releasing the claim (the app refuses a
   boundary change on a claimed function): the function became `func_<prologue address>` and the same C scored 650.
   An earlier `split_gap` proposal for the same words had been refused twice; `trim_start` is the action for words
   before the entry.
2. `gMainThread[0x20B + i * 4]` -> `gMainThread[0x20B + (i << 2)]` (or `(gMainThread + 0x20B)[i << 2]`): 650 -> 0
   (fast_judge, confirmed by the app's judge). The target keeps the byte offset in its own register stepped by 4 and
   adds the table's `%hi` each time (`lui $v0; addu $v0, $v0, $s0; lbu $v0, %lo(sym)($v0)`); with `i * 4` the address
   is reduced to one pointer (`lui; addiu` before the loop, `lbu 0($s0)`). Hypothesis (not read in loop.c): the
   multiply is a giv the address combines with, the shift only reduces to an offset giv. The library's
   `index_shift_spelling` makes this edit and `prove_chain.py --families index_shift_spelling` reaches 0 in one child
   from the saved best.

Failed experiments that would otherwise be repeated:

All 650: `*(gMainThread + 0x20B + i * 4)`, `gMainThread[i * 4 + 0x20B]`, `(gMainThread + 0x20B)[i * 4]`, a record view
`((struct { u8 a, b, c, d; } *)(gMainThread + 0x208))[i].d`, `((u8 (*)[4])(gMainThread + 0x208))[i][3]`. A separate
offset variable stepped `j += 4` in the `for` header: 235.

What is controlled evidence and what is one function:

One function. The shift-versus-multiply result is measured on it alone; the fill-word start is the shape the app's
start check (`app/start_boundaries.py`) does not flag yet (the word is a store, so not "dead", and the function was
already aligned): repair list 1797924211-7504.
