---
title: IDO -O2 pak checker page map: a scan over two-byte units, unrolled twice, is one for over a union
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's controller pak checker, the static helper that sets up the inode page map (179 instructions), in an N64 puzzle
game whose default profile is `-O1 -mips1`. Its saved best was 10011 under that default after many attempts, and an older
source 4402 under the profile above. `bnel`/`beql` and filled branch slots say `-O2 -mips2`. It clears a 256-byte map,
reads each bank's inode page into the frame, and sets a bit for every page that belongs to another bank.

- `lhu $at, 0($t0); sh $at, 0($s2)` with `$s2 = $sp + 0x158`, then `lhu 0x158($sp)`, `lbu 0x158($sp)`, `lbu 0x159($sp)`:
  one two-byte unit copied whole, a union of a `u16` and a record of two named bytes. m2c makes it `u16 sp158` and an unset
  `unksp159`, types the array `s32 sp58[16]`, and reads the high byte as `(u8) sp158`, which is the low one: a wrong program.
- `subu; andi 1; beqz`, one copy of the body, then two copies a pass up to `$sp + 0x15A`: one `for (i = from; i < 128; i++)`.
- `addiu $s7, 1; andi $s0, $s7, 0xFF; or $s7, $s0, $zero`: a `u8` loop counter, in two registers.
- `andi $a3, $s7, 0xFF` in the `jal`'s slot: the callee's last parameter is `u8`.
- The map cleared four bytes a pass with the cursor stepped before the last store: a plain `for`, and its counter is the scan's.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above; the app then recorded 0. Written from the SDK's shape with typed records it was 0 at
the first compile. From m2c's draft, one step at a time (each a child of the library):

| edit | decomp-repair | score |
| --- | --- | --- |
| m2c's draft | | does not compile |
| the unrolled scan as one `for`, the unit a union | `unrolled_byte_pair_unit_scan_for` | 5120 |
| the goto loop as `for` over a `u8` | `goto_masked_counter_byte_for` | 2534 |
| the clear as one `for`, sharing the scan's counter | `unrolled_field_clear_shared_counter_for` | 350 |
| the callee's last parameter `u8` | `delay_slot_masked_last_argument_u8` | 150 |
| `0xFF` stored through `u8 *`, not `s8 *` | `constant_store_unsigned` | 0 |

What each part of the spelling is worth, every other edit in place:

| spelling | score |
| --- | --- |
| `u8 byte[2]` in the union for two named members (with `s != byte` in the test) | 4950 against 15 |
| the test `s != unit.b.hi` for `unit.b.hi != s` | 15 |
| the table index kept as a pointer, `p = base + (..)` | 355 |
| a second counter for the clear | 57 |
| the call result's local declared above the record the call fills | 12 |
| `x & 0xFF` passed under a word prototype | 5 |

Why the compiler does it (if known), and where it applies:

An array member indexed by a constant is read through the unit's address (`lbu 0($s0)`), a named member straight from its
frame slot; the kind of read then moves the loads and every register after them. Scalars have frame homes at `-O2` in
declaration order from the top, so one local too many above the unit moves it. The frame gave the declarations here: three
words, the `u8`, the unit at `0x158`, the array at `0x58`.

What didn't work (so nobody tries it again):

Keeping the target's unrolled loops, as every saved source did, under either level: `-O2` unrolls them again (4402 at best). Of the library's existing families none makes a child on the draft that compiles; after the first
rule they reach 139 (`increment_ref_split`, `m2c_refinement`) within 400 judged variants, not 0.
