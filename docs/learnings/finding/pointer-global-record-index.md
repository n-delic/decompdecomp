---
title: a pointer global indexed as a record array, not byte offsets (IDO 5.3 spill slot)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

An N64 audio emitter setter (68 instructions, two `u8` parameters, a debug print, an assert, then four field writes on
`emitters[id]`, the emitter table a pointer global reloaded before every access). Built with IDO 5.3 at `-O2 -mips2`
(the project's default IDO 7.1 profile reached only 164). The target spills one value at `0x1c($sp)` in a 0x20 frame:
first the index, then `id * 0xB4`, both compiler temporaries.

The source change, and the measured result before and after (scores, the judge used):

m2c's `extern s32 G;` with `*((T *) (((char *) (G + off)) + K))` and an offset local `off = (unsigned) id * 0xB4`
scored 6 (the local lives at 0x18). Declaring the record (`typedef struct { ... } Rec; extern Rec *G;`) and writing
each access `G[id].unkK`, the offset local removed, was exact (fast_judge and the app's judge, 6 -> 0). The member
read as `u8` must be declared `u8` even where m2c stores it through `s8 *` (an `s8` member gave `lb`, 200).
decomp-repair family `pointer_global_record_index` writes it.

Failed experiments that would otherwise be repeated:

Any extra declared local (`s32 pad`, `char pad[1..4]`, `s16`, `float`, before or after) moves the slot to 0x1c but
grows the frame to 0x28 (9): IDO 5.3 gives each local 8 bytes. No locals at all with byte-offset accesses: 496 (the
multiply reads the index from a register instead of reloading the `u8` parameter home). A block-scoped offset local:
510. `register`, `u32`, K&R parameters: 6. `-g3`: 86; IDO 7.1 same source: 245.

What is controlled evidence and what is one function:

One function. The frame-cost observation (8 bytes per declared local) was measured on this function only.
