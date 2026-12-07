---
title: An 842-instruction N64 scene-setup switch, 84005 -> 0 (struct base register, nested retry loops, chain order)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A scene-setup routine of an N64 game (KMC gcc 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a dozen calls, then a
58-case `switch` on a signed byte (`sltiu 0x3A`, jump table of 232 bytes in .rodata) whose arms call two depth
setters, `initDebrisSlot(0, 0.0f, 1.0f, 0.0f)` and store a task pointer, then a wait loop and an allocation. Many
arms share tails in the target (`j .L...` into a common `initDebrisSlot` / `D_800BCB60 = K` block): that is GCC's
cross-jumping, so every arm was written out in full with its own `break` and the compiler merged them.

The source change, and the measured result before and after (scores, the judge used):

- Saved best was an empty body (84005). A full rewrite from the m2c draft, every arm complete, prototypes
  `initDebrisSlot(s32, f32, f32, f32)` (floats after an int argument go in `$a1..$a3`; `0.0f` shared by two
  arguments comes from `mtc1 $zero` + `mfc1`, while an arm passing `0.0f, -1.0f` loads `move $a1,$zero`), scored 3470.
- The flags word read through `$a0`/`$s0` (`lw ($s0)`, `addiu $s0,$a0,0x15D`) is a struct, not a scalar:
  `struct { s32 flags; u8 pad[0x159]; s8 pick[2]; }`. With a scalar `extern s32` each access was its own `lui/lw`.
- The retry loop `beq v0,v1,loop; beqz v0,loop` is two nested `do { } while`, not `while (r == pick[1] || r == 0)`
  (that gives `xor; sltiu; sltiu; or; bnez`). With both: 40.
- `gTextureBufferBase = gTextureCursor = alloc(n)` stores the cursor first; the target stores the base first:
  `gTextureCursor = gTextureBufferBase = alloc(n)` -> 0 (fast_judge, the app's judge code).
- The app's judge refused every candidate ("Cannot verify bytes at 0x80120C10: multiple ROM overlays cover this
  address"): the jump table's section-base vote probed an overlay address that two overlays share with the strict
  reader. decompdecomp #5946 makes such a probe only reject that base.

Failed experiments that would otherwise be repeated:

- `while (a || b)` for the retry loop (setcc sequence, see above).

What is controlled evidence and what is one function:

One function. The chain-order rule (GCC stores `a = b = v` as `b` then `a`) is general and is the decomp-repair
family `call_chain_swap` (the literal case was already `constant_chain_swap`).
