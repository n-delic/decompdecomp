---
title: A record read through a byte table leaves 8 stray frame bytes (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2
evidence: controlled
date: 2026-12-22
---

A function reads a pointer field of a 0x330-byte record twice, `*(s32 *) (D + i * 0x330)` with `extern u8 D[];`, once
after an `if` that calls. `-G0 -mips3 -mgp32 -mfp32 -O2 -g` gives `.frame` with `vars= 8` although there is no local:
combine folds the address into `lw %lo(D)(reg)` and leaves a `(use (reg))` at the block's label, and that pseudo gets no
hard register and a stack slot.

With the app's judge: the byte spelling scored 14 (stack offsets only, frame 0x30 against 0x28). Declaring the extern as
what it is and subscripting it scored 0: `extern struct { s32 unk0; u8 pad[0x32C]; } D[];` with `D[i].unk0`, or
`extern s32 D[][0xCC];` with `D[i][0]`.

Failed: every cast spelling that keeps the `u8` extern stayed at 14: `((u8 (*)[0x330]) D)[i]`, `((s32 *) D)[i * 0xCC]`,
`((s32 (*)[0xCC]) D)[i][0]`, `((struct ... *) D)[i].v`, `*(s32 *) &D[i * 0x330]`, `(s32) D + i * 0x330`.

One function; the cc1 dumps show the stray `use`, its cause in combine.c is read from the dumps, not from the source.
