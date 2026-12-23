---
title: A GBA key-combination reset check is volatile key reads, a DmaFill16 block and a plain wait loop
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 60-instruction GBA leaf-style routine
(`push {r4, lr}`, `add sp, #-4`, the DMA3 registers at `0x040000D4`) under old_agbcc `-mthumb-interwork -O2`. It reads
`0x04000130` (keys), clears a RAM flag and a sound register, fills `0x400` bytes of palette with `0x7FFF` by DMA3,
waits for the keys to be released, then calls a soft-reset stub. The saved best (m2c's draft through the permuter)
scored 1370.

The source change, and the measured result before and after (scores, the judge used): plain C (the SDK's DmaFill16
shape, `volatile` key reads, `while ((KEYS & key) == 0);`) judged 0 at the first compile. From the saved best the
edits are:

- the DMA stores through `volatile u32 *dmaRegs` with the discarded `dmaRegs[2];`, the fill temp `volatile`: 1370 -> 760;
- the key reads `*(volatile u16 *)` and the `if` around an empty `loop_N: goto` as `while (!(...)) {}`: -> 200;
- the address held in a `lit_HEX` local written at its use (`assignment_at_use`): -> 0.

decomp-repair #4989 does the first two (a second site of `gba_dma_register_block_constant_base`, and
`gba_io_read_volatile_wait_loop`); `assignment_at_use` already did the third.

Failed experiments that would otherwise be repeated: making only the key reads volatile (3480) or only the loop a
`while` (1800) is far worse than both together; dropping the discarded control-word read scores 210 from the match.

What is controlled evidence and what is one function: one function; the steps were judged one at a time with the app's
exact judge.
