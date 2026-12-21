---
title: A score of 1 with no differing rows on an overlay's switch: the judge couldn't read a table past other segments
kind: finding
compiler: IDO 7.1 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 182-instruction update in an N64 racing game's overlay: three float fields clamped to 2.0, then a nine-case `switch`
through a jump table (`sltiu`, `lui $at`, `lw $t2, %lo(jtbl)($at)`, `jr $t2`). `ido-7.1 -O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul`. Its C had every instruction right and still scored 1, "the ROM has no bytes at
D_801950C8 for your data", through 21 attempts and three "exact" reports. No spelling of the C changes that score.

The import had cut one overlay into several code segments with other code and raw bytes between them, and the
overlay's .rodata lies after the last one: 0x20D84 bytes past the end of the segment whose switches read it.
`split.slot_data` maps only the raw bytes right after a bank, and only when no other slot's bank holds those addresses.

The source change, and the measured result before and after (scores, the judge used):

No source change. `split.bank_tables` maps each table that a bounds-checked dispatch of the bank reads at the bank's
own ROM-to-RAM offset in a raw `bin` segment, when every entry is an instruction of the bank, for that bank's code
only. Standalone judge (`fast_judge.py`): the autopilot's saved C 1 before, 0 byte-identical after. In that game it
maps 35 tables of six banks.

Failed experiments that would otherwise be repeated:

- Rewriting C at a score of 1 with "no rendered differences": read the problem line (`fast_judge.py --diff`) first. "The
  ROM has no bytes at" is the reader's gap; "differs from the ROM" with a case list is a wrong case label.

What is controlled evidence and what is one function:

The same C with the labels of two cases exchanged still scores 1 after the change, now with the two wrong cases named,
so the table is compared and not skipped. The refusals (an entry outside the bank, always-loaded memory at the
address, a table inside code) are tested on synthetic ROMs in `tests/test_judge_data.py`. The score is one function.
