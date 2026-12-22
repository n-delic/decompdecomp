---
title: "KMC -g: an addressed scalar with an unread pad is one matrix"
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 68-instruction function passes `&sp50` to a call that writes a 3x3 float matrix. The saved source declared
`s32 sp50; u8 sp60[0x20];` (the pad never read). With `-g` added to the profile it scored 1: the target takes the
matrix's address at `0x50($sp)`, ours at `0x70`, because an addressed scalar gets its frame slot after the arrays.

Declaring one `f32 sp50[3][3];` and dropping the pad gives 0 (app judge). Each half alone scores 6
(`s32 sp50[10];` with the pad kept, or the pad dropped with the scalar kept). The library reaches it only as a combined
step: `prove_chain.py --families stack_object_extent,search_frame_pad_drop --combine 8`.

One function; not a claim about other profiles.
