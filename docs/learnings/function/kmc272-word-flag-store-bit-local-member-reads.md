---
title: A flag store behind two record loads: struct member reads, a word store and the shifted bit kept in its local (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A per-effect update over a table of 0x330-byte slots (183 instructions, an N64 game), under
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile its matched neighbours use (970 under the project's flags).

The source changes, from a saved best scoring 390 under that profile (app's judge, confirmed by `suggest`):

- The target sets a global flag with `sw`; the C declared it `s8` (460 alone).
- `sllv $a1,..; and $v0,$a1,..`: `(bit = 1 << x) & mask`, not `bit = (1 << x) & mask` (350 alone).
- The target loads the record's flag words before storing the global. A `*(s32 *)(p + K)` cast is held behind a store to
  a scalar global; a struct member access at a varying address is not, so the update `p->unk13C |= 0x20` and the test
  `p->flags & 2` are written as member accesses (390 each alone).

All together: 0. decomp-repair rule `word_flag_store_and_member_flags` offers them as one child.

Failed experiments: a typed array of slot records subscripted in the loop (`effectSlots[D[i]].flags`) makes the loop
hoist the index table's address and reload the index after the float store (1706); a byte offset local
(`off = D[i] * 0x330`) with `lui/addu/lw` through the symbols is the target's shape. Reordering the three tail
statements with casts alone stops at 270.

One function; a controlled result for the steps' scores, not for how common the shape is.
