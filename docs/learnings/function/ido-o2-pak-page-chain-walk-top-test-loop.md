---
title: IDO -O2 pak file state: the page chain walk is a for (;;) with a break over a two-byte page unit
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's controller pak file state (117 instructions) in an N64 puzzle game whose default profile is `-O1`. The saved best
was 11042 under that default and an empty, wrong program (one unused local); an older source was kept at 3250 under the
profile above. `bnel`/`beql` and filled delay slots say `-O2 -mips2`. It reads a 32-byte directory entry into the frame,
then follows its page chain, reading an inode page whenever the bank changes.

- `addiu $t4, $sp, 0x3E; lhu $at, 0($t4); sh $at, 0($s4)`, then `lhu 0x34($sp)`, `lbu 0x34($sp)`, `lbu 0x35($sp)`: a two-byte
  unit copied whole, a union of a `u16` and a record of two named bytes. m2c writes a `u16`, an unset `unksp35` and `(u8) sp34`,
  the low byte: a wrong program.
- The exit test at the loop's top and `b` back to it at the bottom: `for (;;) { if (page < first) { break; } .. }`. A
  `while (page >= first)` is rotated.
- `andi $a3, $t9, 0xFF` in the `jal`'s slot: the callee's last parameter is `u8`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above; the app then recorded 0. Written from the SDK's shape with typed records, the first
compile was 65; the two starting values the other way round (`pages` before `bank`) 5; the unit's member first in `!=` 0.

From m2c's draft: 4299, then 0 with one child of decomp-repair `m2c_directory_page_chain_walk`. The library without that rule
reached 3031 in 400 judged variants. From the 65 it reaches 0 by itself (`allocation_initialization_order`, `narrow_widening`),
and from the `while` form too (`loop_goto_form`).

What each part of the spelling is worth, every other edit in place:

| spelling | score |
| --- | --- |
| `while (page >= first)` for the top test and `break` | 1400 |
| the callee's bank parameter `s32` | 200 |
| a status local for each call instead of one | 20 |
| the bank's `u8` declared above the frame records | 15 |
| `bank != unit.b.bank` for `unit.b.bank != bank` | 5 |

Why the compiler does it (if known), and where it applies:

Scalars have frame homes at `-O2` in declaration order from the top, so the status locals and the byte move the records below
them. The frame gives the declarations: two words (status, page count), the inode page at `0x58`, the entry at `0x38`, the unit
at `0x34`, the byte last.

What didn't work (so nobody tries it again):

On an earlier hand draft with byte offsets and a `u8 *` into the page halfword (3310 here), the edits are mostly worse alone: the
entry's record 3455, the loop's form 3569, the bank's own local as the argument 5854. The union alone is 2124; only together 0.
