---
title: IDO 5.3 -O2 audiomgr assert ternary macro closes 11-row register rotation
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

## What the function looked like and the exact compiler and flags

`func_80204E0C` (`audioBuildFrameTask`, 129 instructions, N64 `aero-fighters-assaul`) is `__amHandleFrameMsg` from the N64 SDK `_audiomgr.c`. The project default compiler (`ido-7.1`) scored `675` on the saved raw-offset best (`u8 *arg0`, 4-argument `rspLogEvent`, and reordered `0x24`/`0x20`/`0x18` stores). Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the saved best scored `335`.

## The source change, and the measured result before and after

Measured with `fast_judge.py` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` and confirmed exact (`score 0`) via `suggest`:

1. **SDK structs + natural store order + 2-argument `rspLogEvent` (`335 -> 55`)**:
   Replacing raw `u8 *arg0` offsets with the N64 SDK `AudioInfo` / `OSScTask` / `OSTask` / `Acmd` structs, natural store order (`0x18`, `0x20`, `0x24`, `0x1C`, ...), and `rspLogEvent(0, 0x2C)` eliminated every stack, order, and operand diff, leaving 11 pure regalloc rows (`score 55`): a 3-register cyclic rotation among `cmdp` (`$v1` vs target `$a3`), `&gAudioBufferIndex` (`$a2` vs target `$v1`), and `&gAudioPoolBufs` (`$a3` vs target `$a2`).

2. **Assert ternary macro (`55 -> 0`)**:
   Rewriting the `assert` check from an `if` statement to the N64 SDK `assert` macro's ternary expansion:

   ```c
   // Before (score 55, 11 regalloc rows):
   if (cmdLen > gAudioDlSize) {
       faultAssert("cmdLen <= AUD_DL_SIZE", "_audiomgr.c", 0x1AE);
   }

   // After (score 0, exact match):
   ((cmdLen <= gAudioDlSize) ? ((void)0) : faultAssert("cmdLen <= AUD_DL_SIZE", "_audiomgr.c", 0x1AE));
   ```

   Hypothesis (not confirmed in IDO source): the ternary form alters uopt's live-range / register-coloring priority order across the post-`alAudioFrame` block, placing `cmdp` in `$a3`, `&gAudioBufferIndex` in `$v1`, and `&gAudioPoolBufs` in `$a2`.

Queued `assert_ternary_guard` + rule-engine string-literal preservation (`rules.rs` line 264 slices template substitutions from `&part.clean` where string literals are blanked instead of `source`) as repair request `1797879676-02e3`.

## Failed experiments that would otherwise be repeated

All tested against the `score 55` SDK-typed candidate under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`:

- Adding `-g3`: broke prologue delay slot (`sw $a1, 0x44($sp)` became `nop`) and left the same register rotation.
- Changing `gAudioBufferIndex` from `s32` to `u32`: `55` (unchanged).
- Changing return type from `s32` to `u32`: `55` (unchanged).
- Moving `Acmd *cmdp;` declaration last: `64` (worse).
- Dropping `OSScTask *t;` local (`info->task.*` directly): `55` (unchanged).
- Adding `register` to `Acmd *cmdp;`: `55` (unchanged).
- Grouping `gAudioPoolBufs` and `gAudioMesgQueue` in an `AMAudioMgr` struct: `55` (unchanged).

## What is controlled evidence and what is one function

- Controlled single-edit result on this function: changing only `if (cmdLen > gAudioDlSize) { faultAssert(...); }` to `((cmdLen <= gAudioDlSize) ? ((void)0) : faultAssert(...));` dropped the score from `55` (11 regalloc rows) to `0` (exact match).
- Single-function observation (`aero-fighters-assaul/func_80204E0C`), applicable to other N64 SDK functions compiled with IDO 5.3 `-O2` that use `assert(...)`.
