---
title: Dead frame-slot copies with a parameter-plus-constant slot
kind: function
compiler: SN GCC 2.8.1 / KMC GCC 2.7.2 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 17-instruction leaf-with-one-call in an N64 game (saved profile KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`;
its matched look-alike is SN GCC 2.8.1 `-G0 -mips3 -O2`). Frame 0x48; it stores `$a1` to slots 0x18, 0x30, 0x28,
stores `arg0 + 8` (`addiu $a0, $a0, 8; sw $a0, 0x38($sp)`), passes `&sp38` to a call, then copies 0x28 -> 0x20 and
0x18 -> 0x10. Nothing reads the copies: they are dead stores into memory-resident aggregate locals, which GCC 2.x
keeps. Each slot is 8 bytes apart, so each local is an 8-byte aggregate (`s32 spXX[2]` or a two-word record).

The source change, and the measured result before and after (scores, the judge used):

The saved best (scalars `sp18`, `sp20`, ... behind m2c's `arg1 = arg1_in` scaffolding) scored 525 (app judge,
`fast_judge`). Declaring six `s32 spXX[2]` locals in offset order and writing each slot store as `spXX[0] = ...`
(the slot-address argument as `sp38`) scored 0 under both KMC 2.7.2 and SN 2.8.1. The look-alike's spelling
(`typedef struct { s32 a; s32 b; } H; H v, x, w, z, y; s32 t;`) also scored 0 under SN 2.8.1 and 60 under KMC
(the `lw $ra` scheduled one row later); the app recorded the SN trial.

decomp-repair's `frame_slot_copy_records` already rebuilt this shape from the target, but declined any instruction
it did not know: a slot holding a parameter plus a constant. It now reads `addiu rd, rs, imm` off a parameter as
`(s32)p + imm`, and its child scores 0 from the saved best.

Failed experiments that would otherwise be repeated:

None by hand: the matched look-alike (`similar.py` / `neighbours.py`, 76% similar) gave the shape at once. Every
library child of the scalar saved best stayed far off, since no rewrite of scalars restores dead copies.

What is controlled evidence and what is one function:

One function. The rule that aggregate locals keep dead stores at -O2 is already recorded with the family.
