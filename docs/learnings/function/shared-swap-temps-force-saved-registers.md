---
title: shared swap temps force saved registers
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mfp64
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 1,440-instruction N64 loader that byte-swaps a header and six record arrays (three of 0x58 bytes, three of
0x50) and calls nothing, yet saves $s0-$s6 in a 0x20 frame. The function's own profile,
`sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`; no flag change was needed.

The source change, and the measured result before and after (scores, the judge used):

- The saved registers come from register pressure, not from a vanished call. The 0x58-record swap computes its
  eleven fields into locals and stores them afterwards, and those locals are declared at FUNCTION scope, so the
  three loops share them: they become global pseudos (t9..t0, a3, a0 in the target, the same set in all three
  loops), which fill every caller-saved register and push the long-lived record counts into $s0-$s6.
  3655 -> 1420. The same locals declared inside the macro's block changed nothing (block-local pseudos).
- A fresh pointer at a loop boundary (`d = c;` before the first 0x50 loop, `e = d;` before the last): 1420 -> 1175
  and 920 -> 795 (decomp-repair `loop_chain_cursor_split`).
- The record-size products read the stored header fields (`b = a + W(h,8) * 0x58;`) instead of the counts:
  1175 -> 925 (decomp-repair `stored_field_reread`).
- `i = 0; if (n0 > i) {` for each 0x58 loop (`guard_counter_compare`) and `temp = h + 0x20;` (`temporary_hoist`):
  735 -> 665. The counter must be zeroed in the header block (the target's `move $t3, $zero` sits there) but its
  priority must land between two swap locals; the compare that names it does both.
- `W(h,4) = SWAP(w4);` stored directly and the later count read written as a plain `W(h,4)`: 665 -> 0. CSE drops
  the field's equivalence at the next pointer store, so the plain read reloads it as the target does; the earlier
  `volatile` read was scaffolding.

Failed experiments that would otherwise be repeated:

`-fno-schedule-insns` (the swap locals then look right, but the 0x50 loops break), `-fno-caller-saves`, `-O3`,
`-mips2`, SN 2.7.2 profiles; reordering the header statements (sched1 sinks every load to its first use, so the
order never mattered); casts on the record-size multiplies.

What is controlled evidence and what is one function:

One function; the two new families were proven on it with prove_chain (1420 -> 1040 -> 800).
