---
title: narrow param conversions emit after word param copies
kind: finding
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -mgp32 -mfp32 -O1 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 148-instruction N64 text-line drawer (GCC 2.7.2 front end, SN 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1 -g`; the KMC
2.7.2 build of the same flags fills fewer delay slots and was 200 points worse). Parameters `(u8 *str, s16 len,
u32 width, s32 offset, u8 draw)`. The saved best (35) carried a hand-built frame
`struct { u8 chr[15]; volatile u8 mode; } text;` with `text.mode = draw;` at the top and `s32 mode = text.mode;
if (mode)` in the loop. The remaining rows were the prologue's parameter copies in the wrong order
(`move $s0,$a2; move $s1,$a3; move $s3,$a1` where the target has `$a1, $a2, $a3`) and `$v0`/`$v1` where the target
reads the draw flag through `$t0`.

The source change, and the measured result before and after (scores, the judge used):

1. The `$t0` rows are reload's register: the target's `draw` is a plain parameter that global.c leaves without a hard
   register (every saved register is in use), so reload stores the stack argument (`lbu $t0,0x7b($sp)`) into a spill
   slot (`sb $t0,0x37($sp)`) and reloads it before the test. The struct's volatile byte imitated that slot. Using
   `draw` directly and declaring the buffer as a plain `u8 chr[2]` (the code writes two bytes; an array is rounded to
   8 bytes, so the byte spill slot lands at 0x37 as in the target; `chr[15]` rounds to 16 and moved the slot and the
   frame to 0x70) went 35 -> 15.
2. GCC 2.7.2's `assign_parms` (function.c) copies word parameters out of their argument registers at once, but a
   promoted narrow parameter's conversion (`(set (reg:HI) (subreg:HI (reg:SI a1-copy)))`) is queued and emitted
   after all of them; combine merges the copy into the conversion, so the move from `$a1` lands after `$a2`'s and
   `$a3`'s. The target's order `$a1, $a2, $a3` with `len` narrow therefore means `width` and `offset` were narrow
   too: `u16 width, u8 offset` (with the local copy `u8 off = offset`) gave 0. `s16`/`u16`/`s8` offsets with a
   local of the same type also give 0; a narrow parameter copied into an `s32` local adds the extension (200-310).

Failed experiments that would otherwise be repeated:

- Every reordering of the declarations or of `s32`/`u32` for the word parameters compiles identically (15).
- `s32 len` with a cast at the call: order right, but the loop's `--len` and the call argument change (355-635).
- Keeping the struct and changing how the flag is read (`u8 mode`, an extra `u8` copy, `if (text.mode)`): 35-155.

What is controlled evidence and what is one function:

One function; the `assign_parms` order is read from the `.rtl`/`.combine` dumps (`insn 8` after `insns 10, 12`)
and holds for any GCC 2.x prologue with promoted parameters. decomp-repair families: `frame_struct_spill_param`
(step 1) and `param_copy_order_narrow` (step 2).
