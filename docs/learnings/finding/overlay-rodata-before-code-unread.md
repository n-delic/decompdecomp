---
title: An overlay's jump tables linked before its code were unread, so no switch there could be byte-identical
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's menu overlay (`code_80222D60`, SN GCC 2.7.2 `-G0 -mips3 -O1`) links its .rodata ahead of its .text:
its switches' jump tables sit in the 0x120 bytes before the first function (`jtbl_80222C40`, `jtbl_80222CD8`). The
import's splat config starts the code segment at the first function and leaves those bytes in the raw `bin` segment
before it, with no address. The judge's ROM reader found no bytes for the candidate's jump table and reported "the ROM
has no bytes at D_80222CD8 for your data", which keeps the link from being byte-identical. The diff then falls back to
rows, where every overlay symbol the target's stored relocations lack (`lui $at, 0x8023` against `%hi(raceEntryOrder)`)
costs 150 as a wrong address.

The source change, and the measured result before and after (scores, the judge used):

No source change: `split.leading_data` maps the raw bytes right before a code segment at that segment's offset, from
the lowest jump table its own switches read there up to its code, when every such table jumps into the code and no
other segment holds those addresses. Standalone judge (`fast_judge.py`), before and after:

- a matched 2-case race-end screen initialiser (its saved exact source): 300 before, 0 byte-identical after;
- a 593-instruction menu state machine whose candidate has every instruction right: 300 before; after, the judge
  compared the table and found the source's cases 9 and 10 on the wrong label (`your data for D_80222CD8 differs`),
  which the source then fixed (0, byte-identical).

Failed experiments that would otherwise be repeated:

- An integer address for the overlay datum (`*(u8 *)(0x802288C0 + i)`) avoids the relocation rows but GAS expands it
  as `addu $at, $idx, $at` where the symbol's macro writes `addu $at, $at, $idx`: the target named a symbol.

What is controlled evidence and what is one function:

The reader change is tested on synthetic ROMs (`tests/test_judge_data.py`); the scores are one overlay of one game.
