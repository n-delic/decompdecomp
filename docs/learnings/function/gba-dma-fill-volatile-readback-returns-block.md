---
title: a GBA DMA zero-fill needs the SDK macro's volatile accesses, and the allocator returns the block (220 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 22-instruction GBA allocator: allocate, then zero the block with DMA3 (`0x040000D4`, control `0x81000084`) and
return it. `old_agbcc -mthumb-interwork -O2`. The machine draft was `void`, with a plain `s16` stack temp and plain
register stores.

The source change (the SDK's `DmaFill16`): a `volatile u16` temp, three stores through `vu32 *`, a discarded read of
the control word, and `return p;`. The target's `pop {r1}; bx r1` with nothing writing `r0` after the call is what says
the result is returned. A source written from the SDK macro was byte-identical on the first compile.

Measured from the saved best (220): all volatile accesses plus the read-back 25, then returning the call's result 0.
Any one of the temp, a register store or the read-back left plain scored 1300 or worse, so they are one edit.
Returning the value alone raised the raw draft from 1075 to 1410.

Rules: decomp-repair `gba_dma_register_block_volatile` and `thumb_void_returns_call_result` (PR #4820). Controlled
result on one function.
