---
title: A pointer word loaded again after a store is a member read; a raw cast at a fixed address survives the store (370 -> 0)
kind: finding
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 78-instruction N64 options-menu row refresh: three rows of a record table (0x34 bytes, five language texts, a pointer
to the row's value) get a scaled volume, a scaled volume and a counter, then three `sprintf` calls print them. Its saved
profile was the sibling build `sn-n64-272-0004` at `-O2`; it is `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The table's address sits in `$s0`. In the target the first row's pointer is loaded twice off it, `lw $v0, 0x30($s0)`,
with the `swc1` stores through the three pointers in between; ours loaded it once, into `$a0`.

The source change, and the measured result before and after (scores, the judge used):

Standalone judge, under build 0006, each row a change to the saved best with its fences opened and its one wrong-typed
read (`(f32)*(s32 *)` on a float field, 160 points) put right:

| how the row's pointer word is read | score |
| --- | --- |
| `*(char **)(base + 0x30)` | 370 |
| `((char **) base)[12]` | 0 |
| `((struct { char *v; } *)(base + 0x30))->v` | 0 |
| `((OptRow *) base)[0].value` | 0 |
| `*(char * volatile *)(base + 0x30)` in the second read only | 0 (by accident, not the source) |

The plain record source is exact at once: `gOptionRowTable[0].value->value = gSfxVolumeLevel * 111.111115f;` and
`sprintf(gOptionRowTable[0].text[gLanguageIndex], "%s - %2.0f", gSfxVolumeLabels[gLanguageIndex], gOptionRowTable[0].value->value);`.

The rule, read in GCC 2.7.2's public `cse.c` (`note_mem_written`; the SN build's own source is not public, so that it
is the same there is a hypothesis the scores agree with): a store through a pointer plus an offset (`swc1 x, 4($v0)`)
is taken for an element store, and drops only the remembered references that are in a structure or at a varying address.
`*(char **)(base + 0x30)` is neither, since cse knows `base` is a symbol, so its value is reused. A member or a
subscript is marked in-structure and is loaded again. So a second `lw K($sN)` after a store and before any call says
"member or subscript", and a missing second load says the raw cast is ours.

decomp-repair's `global_array_member_read` does it since #3901 (it wanted the symbol itself before).

Failed experiments that would otherwise be repeated:

- Under the saved profile the exact source scores 2380, worse than the saved best's 1575: the earlier
  notes' flat rewrites (2720 to 5506) were judged by the wrong build. Build 0006 at `-O1`: 4540.
- Only the value a record member (`(*(OptValue **)(base + 0x30))->value`), the pointer still a raw read: 705.
- The two products written into the stores instead of `t1`/`t2`, the raw reads kept: 1230 (865 with the pointer reads as
  members and the value as a record's): with raw pointer reads the locals hide the difference.
- From the m2c draft under build 0006 the library needs no new repair: `symbol_run_pointer` 3345 -> 1760,
  `field_struct_view` 690, `m2c_word_table_draft` 240, `float_literal_global` 15, `base_offset_member_index` 0. From the
  saved best it stopped at 530. Start a chain from the draft as well as from the best.

What is controlled evidence and what is one function:

One function. The pointer-read table is controlled (one spelling changed at a time). The reason comes from the source of
the public 2.7.2, not from a dump of the SN build.
