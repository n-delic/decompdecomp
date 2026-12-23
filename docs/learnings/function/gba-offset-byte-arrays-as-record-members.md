---
title: two byte arrays reached by byte offsets are members of one record (old_agbcc)
kind: function
compiler: old_agbcc -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction GBA pool reset (`push {r4, r5, lr}`, two `for (i = 0; i <= 0xFF; i++)` loops over byte arrays at
`+0x40C` and `+0x50C` with `strb` and `ldrb; orrs; strb`, then four constant stores), old_agbcc
`-mthumb-interwork -O2`. The array addresses are computed once before each loop (`ldr =0x40C; adds r1, r3, r0`).

The source change, and the measured result before and after (scores, the judge used):

A typed record with `u8 ids[0x100]; u8 flags[0x100];` was exact at the first compile (app's judge). The searched best
(570, m2c shape) and byte-pointer spellings (`*((u8 *) p + 0x40C + i)`, 1835; the families reach 735) were not.
`((struct { u8 pad[0x40C]; u8 e[1]; } *) p)->e[i]` in place of the offset sum gives 200, then
`field_struct_view_printed` gives 0. decomp-repair rule `arm_offset_byte_array_member` (#4921).

Failed experiments that would otherwise be repeated:

`&record->e[i]` held in a `u8 *` temp and then stored through: still 1835; store to the member itself.
A cast to `u8 (*)[0x100]` at the offset: 1835. `-O1` trials of the searched best: 260, not needed.

What is controlled evidence and what is one function: one function.
