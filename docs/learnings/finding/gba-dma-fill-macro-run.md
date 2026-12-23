---
title: a boot routine's run of DMA3 fills is the SDK fill macro, four times
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
fix: Consecutive DMA3 fills from one stack word (`str r4, [sp]` before each) are the SDK `DmaFill32` macro, each a block with its own `volatile u32 *` to 0x040000D4 and a discarded read of the control word; a callee m2c gives the last read-back as an argument takes none.
---

What the function (or case) looked like and the exact compiler and flags:
An 84-instruction boot routine: WAITCNT set, four 32-bit DMA3 fills (0x85001F28, 0x85010000, 0x85006000, 0x85000100), two
calls, then the interrupt and display registers. old_agbcc -mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used):
The app's judge. The m2c draft scored 4035, the saved best 3587. Written as the macro (a volatile tmp, a block per fill,
the call without an argument) it was 0 on the first compile. The extended decomp-repair rule
`gba_dma_register_block_constant_base` reaches 0 from the draft in one child (RetroReversing/decomp-repair#5186).

Failed experiments that would otherwise be repeated:
A `volatile u32` temp and the register pointer declared in the same block, one temp per fill, gave each temp its own stack
slot (1077); the pointer in a nested block shares one slot (0). Keeping m2c's argument on the call read the register again
(2537).

What is controlled evidence and what is one function:
One function; the per-variant scores are controlled.
