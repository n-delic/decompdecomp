---
title: A GBA table read at a fixed address plus a scaled index is an array at that symbol, records included
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, `old_agbcc -mthumb-interwork -O2`, judged in the app. About a hundred open functions had a saved source
spelling a table as integer arithmetic (`*(s32 *)(0x030053C0 + (kind * 0xC))`, 25 functions on that one 12-byte record
table). A 28-instruction state change stayed at 220: the target loads `=0x030053C0` before it loads and scales the
index, ours after.

The source change, and the measured result before and after (scores, the judge used):

`D_030053C0[kind]` as an array of 12-byte records (`extern s32 D_030053C0[][3]; D_030053C0[kind][0]`, or a record with
a field): 220 -> 0, one edit on the saved best. The same edit alone: a 12-instruction leaf 210 -> 0 (`D_ADDR[i]`), a
44-instruction function 220 -> 0, a 28-instruction one 865 -> 0 where the draft read `s32` and the target `ldrb`
(`extern u8 D_ADDR[]`). Closer without reaching 0 on others (1400 -> 205, 425 -> 50, 500 -> 10, 955 -> 200).
decomp-repair `fixed_address_indexed_array`: record strides, narrower elements only where the target's own load of the
table is narrow, and the symbol under the same byte arithmetic. `constant_address_table_symbol` covers only a plain
index scaled by the element's size.

A plain rewrite of the 28-instruction state change was also exact: the animation reset as an inline helper taking
`table[kind].base + 7`, a local for the object's animation pointer inside it, `flags &= 0xF7` through a `u8 *`.

Failed experiments that would otherwise be repeated:

- `*(s32 *)((u8 *)0x030053C0 + kind * 0xC)`, and removing the saved best's `do { } while (0)`: 220, identical code.
- Byte arithmetic on a symbol (`*(u8 *)(D_030053C0 + kind * 0xC)` or the `s32` read): 215.
- Narrowing every table whenever the function loads a byte anywhere scored better on a pointer table (5055 -> 4770)
  but reads a pointer as a byte: not a faithful program.

What is controlled evidence and what is one function:

The array spelling was measured with the judge on the open functions with the shape. The explanation (a symbol is an
address operand of its own, an integer address is folded into the sum) is a hypothesis not checked in the compiler's
source.
