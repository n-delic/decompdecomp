---
title: frame struct pointer members hide spilled invariants
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 1,005-instruction stream parser (two nested record loops inside a room loop), SN64 GCC 2.7.2 `-O1`. The target
stores `&local+0x1b/1c/1d` to 0x3c/0x44/0x4c($sp) before the room loop and reloads them at calls: those are reload's
spill slots (8-byte slots, word at +4), not locals. The saved best modelled them as frame-struct pointer members
(`sp3C = &sp1B;`).

The source change, and the measured result before and after (scores, the judge used):

1. Write `&sp1B` at each use, drop the members (alone: 910 -> 1392, the frame shrinks and loop.c's budget shifts).
2. Sink `u16 *pos = &D_800B2D14;` from the guard into the one `if` block that uses it (with 1: 142, fast_judge and the
   app). loop.c's `-dL` dump: with the addresses as real invariants, `&id` (fp+30) and 0x66666667 are "not desirable"
   in the outer loop and stay in the inner preheader ($s5, $s6), as in the target.
The decomp-repair family `frame_address_alias_inline` (PR #2812) emits both edits as one child.

Failed experiments that would otherwise be repeated:

- Using an `id` pointer for the marker ID calls: 1082; with reserved[9]: 1060 (magic constant then reloaded).
- `nopos` (no pointer local at all): 1557-2117.
- Dropping the `(u16)` cast in the sort index: CSE merges `i+1` with `++i` (497); increment moved to the loop end:
  beql instead of beqz (342-447).
- Frame: the target leaves 0x50-0xa7 unused (11 wasted 8-byte slots) where ours leaves 6; padding the struct moves
  the spills (129 with 9 stack rows), so the 0x28 bytes are slots reload allocates after the spills.
- Volatile sort macros are scaffolding: plain `u16 *` scores the same 142.

What is controlled evidence and what is one function:

One function; the loop.c budget explanation is a hypothesis from its dumps.
