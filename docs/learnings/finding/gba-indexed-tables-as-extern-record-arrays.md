---
title: Indexed ROM tables need extern record arrays, not constant-address casts, on GBA
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 92-instruction object spawner that indexes two ROM tables by a kind (strides 0xC and 0x1C). The target loads one
table address, keeps it (in `r9` for one table's row, `r6` for the other's base) and reaches the second member with
`adds r1, #8` or `adds r6, #4` instead of a second literal load.

The source change, and the measured result before and after (scores, the judge used):

`extern Entry D_083C46B8[];` and `extern Type D_080229A8[];` with member reads (`table[kind].type`,
`table[type].size`, `table[type].init`): 0, the app's judge. With the rest of that source unchanged:

- the first table as `((Entry *)0x083C46B8)[i]`: 1672
- the second table as a cast: 2960; both casts: 2840
- the RAM counter and pointer array as cast constants instead of `extern` declarations: 1755

m2c's draft (3125) spells every member as its own absolute constant, and `prove_chain --families all` (400 of 647
children judged) improves nothing.

Failed experiments that would otherwise be repeated:

Byte-array externs on the raw draft, with no record type, score 4205 (3705 with a typed DMA3 block): the steps only
pay off together.

What is controlled evidence and what is one function:

The scores above are controlled edits of one function's exact source. That other functions behave the same way is
not measured.
