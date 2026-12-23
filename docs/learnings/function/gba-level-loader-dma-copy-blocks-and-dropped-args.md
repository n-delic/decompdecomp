---
title: GBA level loader: DMA copy blocks, register-held arguments and an inline getter for the second lookup
kind: function
compiler: old_agbcc -O2
evidence: verified
date: 2026-12-23
fix: Add the arguments `signatures.py` calls missing, write each `lit = 0x040000D4` transfer as a block with its own `volatile u32 *` and read-back, and pass a repeated lookup's result straight into a static inline getter instead of reassigning the base variable.
---

What the function (or case) looked like and the exact compiler and flags:
A 144-instruction GBA level loader, `old_agbcc -mthumb-interwork -O2`: three allocations, a table lookup made twice by
the same call, two "compressed, else `0x040000D4` copy" loads with `0x84000000`, then `mov sb`/`mov sl` for the
saved parameters.

The source change, and the measured result before and after (scores, the judge used):
The app's judge. The m2c draft scored 1755. A typed rewrite (a static inline `loadBlock(src, dst)` that decompresses or
makes the DMA copy, inline getters for the table's entries, the arguments the draft dropped) scored 470. Passing the
second lookup's call straight into the getter, `data = getObjData(lookup(0x1B), id);`, instead of
`base = lookup(0x1B); data = base + getEntry(base, id)->ofs;` took it to 0.

On the draft, by parts: the dropped arguments alone 1755 (no gain), the DMA blocks alone 950, both 740. The DMA blocks
are now the decomp-repair rule `gba_dma_copy_literal_address_blocks`.

Failed experiments that would otherwise be repeated:
`prove_chain.py --families all --max-judged 0` on the draft stopped at 1750 before the rule existed.

What is controlled evidence and what is one function: one function; the per-part scores are controlled.
