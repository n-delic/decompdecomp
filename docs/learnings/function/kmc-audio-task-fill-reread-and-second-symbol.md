---
title: an audio task fill in the SDK's order, its list pointer read again, and a second name for the ucode address
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 104 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): the SDK demo audio manager's
`__amHandleFrameMsg`. It converts the buffer address with `osVirtualToPhysical`, starts the previous buffer's DMA, sets
`frameSamples` from `osAiGetLength`, calls `alAudioFrame`, and, when it made commands, fills the OSScTask (here at
`info + 8`, its OSTask at `info + 0x30`) and sends it to the scheduler. The target stores the task's fields in the SDK's
statement order. It reads `ACMDList[curAcmdList]` again right after storing it as `data_ptr`
(`lw $v0, 0x0($v1); sw $v0, 0x60($s0); lw $v1, 0x0($v1)`), and it builds `D_80015400` twice, once for
`ucode_boot_size` and once for `ucode`.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge-worker (`fast_judge.py`) and confirmed with `compile_and_diff` (recorded 0).

By hand, from the saved best (1805): the tail rewritten from the SDK's source on a task pointer (1275), then:
1. `frameSamples` through a word local, `fs = (frameSize - samplesLeft + 0x60) & ~0xF; info->frameSamples = fs;`. Assigned
   straight to the `s16` member, the AND is narrowed to `andi 0xFFF0`. Through the `s32` local it stays
   `addiu -0x10; and`, and the `sh` truncates (1275 -> 915).
2. `ucode` written through a second symbol at the same address, `func_80015400` for `D_80015400` (the judge resolves
   both). In the SDK these are two linker symbols, `rspbootTextEnd` and `aspMainTextStart`, so cse could not reuse the
   boot size's operand (915 -> 60).
3. The zero stores in the order output_buff, yield_data, then dram_stack. The target is not in the demo's order here
   (60 -> 0).

Reduced to the fewest edits on the saved best, the same match is three steps:
- The `data_size` store moved up beside the `data_ptr` store, out of a search's `{ __typeof__(E + 0) callArg = E; ...
  }` scope (1805 -> 630). Reordering the stores into the SDK's order first is worth less (1805 -> 1535, then the move:
  855).
- `address_second_name` on the ucode store (630 -> 100).
- `ucode_boot = &start;` moved above `ucode_boot_size = end - &start;` (100 -> 0).

decomp-repair #4291 adds rules `narrow_member_store_word_mask_local` (step 1) and `zero_store_pair_below_run` (step 3);
#4292 adds `reread_store_beside_pointed_store` and `address_store_before_its_difference`. With the existing
`address_second_name`, the current library goes 1805 -> 630 -> 100 -> 0 from the saved best. The general gap is on the
repair list: `store_run_move` reads no store of m2c's form `(((T *) p)->f) = v;`, because its base regex takes one `(`.

Failed experiments that would otherwise be repeated:

- `extern char aspMainTextStart[] __asm__("D_80015400");` as the second name: the judge refuses the source.
- `info->frameSamples = 16 + (frameSize - samplesLeft + 80) & ~0xF;` (the demo's own spelling) and
  `(s32) ((...) & ~0xF)`: both 1275 (`andi`).
- Single store moves (`store_run_move`) on the zero stores: 60 -> 50 -> 40 -> 30 -> 20, then no single move helps. The
  pair has to move as a block.

What is controlled evidence and what is one function:

One function. That an AND assigned straight to a narrow member is narrowed to its width (`andi`) while one through a
word local is not is the C front end's shortening. It is general, but measured here only. That cse shares one symbol's
address across two statements, and not two names for one address, holds wherever the judge resolves both names.
