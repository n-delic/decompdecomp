---
title: an audio manager's initialisation from the SDK's shape, the bank tables named a second time, and the frame-size divisor as a conditional
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 339 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): the SDK demo audio manager's
initialisation (`amCreateAudioMgr`'s shape). It sets up the audio heap, DMAs and opens two bank files (music and sound
effects, each `size = end - start; ctl = alHeapAlloc(heap, 1, size); DMA(start, ctl, size); alBnkfNew(ctl, tbl);`) and the
sequence file, fills an `ALSynConfig` on the stack (`0x18..0x3B`, `fxType` a byte at `0x1C`), computes the frame size from
`osAiSetFrequency` and `osTvType`, allocates the command lists and the three `AudioInfo` buffers, makes the message queues
and the audio thread, then an `ALSeqpConfig` on the stack (`0x40..0x5B`), the sequence player, a global `ALSndpConfig`,
the sound player and a free list of sound slots. The saved best was m2c-shaped (`s32 sp18[3]; s32 *sp28; ...`, byte-offset
loops, the manager record reached as `D_8015B420 - 0x238`) at 8323.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge-worker (`fast_judge.py`) and confirmed with `compile_and_diff` (recorded 0).

1. Written from the SDK's shape, typed: the three configs as records filled member by member, `for` loops over
   `am.ACMDList[i]` and `am.audioInfo[i]->...` (alloc, `type = 2`, `info = self`, `data = alloc(4 * maxFrameSize)`), the
   voice ids `for (i = 15; i >= 0; i--) ids[i] = -1;`, the slots as an 8-byte record array, `seqFile->seqCount * 8 + 4`
   written twice (two `lh`; combine turns the second `+ 4` into `| 4`): 8323 -> 4261. The synth config is address-taken
   (`alInit(&g, &c)`), so the loops read `c.heap` from the frame (`lw $a0, 0x2C($sp)`) as the target does.
2. The manager record declared at its own symbol, `extern AMAudioMgr D_8015B1E8;`, not cast off a later member's symbol
   (`(*(AMAudioMgr *)(D_8015B420 - 0x238))`): the `audioInfo` loop then starts at `lui %hi(D_8015B1F0)`, `0($s1)`, as the
   target, not `8($s0)` off the record (4261 -> 3536; reverted on the match, 0 -> 750).
3. Each bank's `alBnkfNew(ctl, tbl)` argument written with the address's zero-padded automatic name, `D_00B8A390` for
   `D_B8A390` (the judge resolves any address-shaped name to its address). In the SDK the size's end
   (`_ctlSegmentRomEnd`) and the table (`_tblSegmentRomStart`) are two linker symbols at one address, so cse cannot keep
   the end address in a saved register across the calls; the target loads it afresh into `$a1`. With one name the frame
   needs `$s4` and every saved register shifts. 3536 -> 1115 (each bank alone: 3126 and 1821).
4. The frame-size divisor as a conditional in the operand, `fsize = (f32) c.outputRate / (osTvType != 0 ? 60.0f : 50.0f);`,
   not m2c's `rate = 50.0f; ..; if (osTvType != 0) { rate = 60.0f; } fsize = (f32) c.outputRate / rate;`: the dividend is
   converted before the test (`mtc1 $v0; cvt.s.w` ahead of `lui $at, 0x4248`), as the target has it (1115 -> 60).
5. The list head's two pointers stored in the order the target has, `sfxActiveList = head - 0x7C;` before
   `sfxListTail = head - 4;` (both after `*head = 0;`): GCC emits them the other way round from the source (60 -> 0).

Library: step 3 is rule `size_end_symbol_reloaded_argument` (decomp-repair #4715; gated on the target's `lui $aN` reload
right before the call, both banks in one child). The module family `address_second_name` (address_alias_spelling.rs) can
rename one use at a time, but its 40 children were all spent on the heap symbol's uses before it reached the bank
arguments here. Step 4 is rule `float_select_literal_operand_ternary` (decomp-repair #4714; from m2c's best alone 8323 ->
7473). Step 5 is offered by `allocation_lever`. Steps 1 and 2 are on the repair list (they need a frame-slot grouping by
passed address, and address arithmetic to name the record's symbol).

Failed experiments that would otherwise be repeated:

- A GCC asm label for the second name (`extern char tbl[] __asm__("D_B8A390");`): the judge refuses inline assembly.
- The divisor as `rate` set before `c.heap = ..` and overridden in an `if` (m2c's shape): 1115; as `if (osTvType) fsize = x / 60.0f;
  else fsize = x / 50.0f;`: 585 more; `(osTvType == 0 ? 50.0f : 60.0f)`: 280 more; `fsize = (f32) x; fsize /= (..) ? 60.0f : 50.0f;` is as
  good as the conditional in the operand (60).
- The two list-head stores in any order that moves `*head = 0;`: 960 to 980.

What is controlled evidence and what is one function:

One function. The second-symbol finding agrees with kmc-audio-task-fill-reread-and-second-symbol.md (the same SDK audio
manager's frame handler, a microcode's boot end and text start) and with the boot thread behind `code_address_second_name`.
