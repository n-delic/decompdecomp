---
title: GBA DMA3 transfer with a volatile while wait is plain C at -O1
kind: finding
compiler: old_agbcc -O1
evidence: verified
date: 2026-12-23
fix: A DMA3 transfer that clears the interrupt master switch and spins on the channel's enable bit: write every register through a `volatile` pointer, wait with `while (*(volatile u16 *)0x040000DE & 0x8000) {}`, and try `old_agbcc -O1` for this function.
---

What the function (or case) looked like and the exact compiler and flags:
A 64-instruction GBA transfer routine (the shape of the AgbEEPROM library's DMA3 copy) in a project built with
`old_agbcc -mthumb-interwork -O2`: `lsls r2, r2, #0x10; lsrs r2, r2, #0x10`, the interrupt switch saved in a saved
register, three separate literal-pool words for the source, destination and control registers, an entry test before the
loop and `=0x040000DE` loaded again for it.

The source change, and the measured result before and after (scores, the judge used):
The app's judge. The autopilot's m2c draft scored 1080 (-O2) and 1070 (-O1). Under -O1: the wait written as `while`
alone 805, volatile register accesses alone 1855, both 0 (`agbcc -O1` 10, any -O2 3495 for the clean source). The one
child is the decomp-repair rule `gba_dma_transfer_wait_volatile`.

Failed experiments that would otherwise be repeated:
The library's families run on the draft under -O2 (228 children) found nothing: the level is what hides it.

What is controlled evidence and what is one function: one function; the per-part scores are controlled.
