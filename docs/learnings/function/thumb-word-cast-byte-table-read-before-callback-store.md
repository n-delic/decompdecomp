---
title: m2c's word read of a byte table, and the callback store it puts first (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA 34-instruction state reset, `old_agbcc -mthumb-interwork -O2`. The m2c draft wrote `p->v = (s16) *(s32 *)(table + i);`
on an `extern u8 table[]`, after `p->f = &sub_X;`. The target loads one byte (`ldr rB, =table; adds; ldrb`) and stores
it before the callback.

The source change: `p->v = (s16) table[i];`, then the callback store after it. The app's judge (`fast_judge.py`):
465 as saved; the read alone 660; the store order alone 610; both 0. The word read is also a different program.

`prove_chain.py --families all` found nothing from 465; with `--combine 10` it reached 200
(`independent_statement_swap` with `symbol_address_local`) and stopped, since no family read the element. The rule
`thumb_word_cast_byte_array_element` (RetroReversing/decomp-repair PR 4900) offers both edits as one child (465 -> 0,
judged; not yet pinned here). `asm_symbol_read_width` reads only MIPS `%lo` operands, so it never fires on ARM.

One function; the rule's negative cases (an `s16` table, a plain element read) give no child.
