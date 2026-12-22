---
title: IDO -O2, a zero store to a global then three to the byte after it, last first, is a four-byte clear loop through a cursor
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

libultra's EEPROM write-packet builder in an N64 game, 43 instructions. It fills a 12-byte packet on the stack, clears four
bytes of the PIF RAM buffer, copies the packet behind them and stores the 0xFE end marker. The project's profile was
`-O1 -mips1`, where about a hundred attempts had stopped at 3496. The closest attempt kept under `-O2 -mips2` was 2569.

**Symptom:** `sb $zero, %lo(G)($at)`, then `sb $zero` at 2, 1 and 0 of `D`, the byte after `G`, which m2c names as a second
global; then `addiu $t2, $sp, 8` and three `lw; swl; swr` words; the 0xFE store sits among them.

**Reading:** IDO `-O2` unrolls `for (i = 0; i < 4; i++) { *ptr++ = 0; }` whole, the first byte through the global's own
name and the others last first through the stepped address. The three words are one record copy: IDO loads a record
*variable* with aligned `lw`s, where a cast of a byte array gives `lwl`/`lwr`.

**What matched:** the SDK's shape, written on the typed records of the matched read-packet sibling (`u32 ramarray[15]; u32
pifstatus;` and a packet of four header bytes and eight data bytes): `ptr = (u8 *) &pifRam;` first, two `for` loops sharing
`i`, `*(Packet *) ptr = packet; ptr += sizeof(Packet); ptr[0] = 0xFE;` and a `u8` address parameter. Exact at once under
`-O2 -mips2`; the same C is 5365 under `-O1 -mips1`.

**The same as edits of the saved best, under `-O2 -mips2` (the app's judge):**

| step | score |
|---|---|
| the saved best, unchanged | 3545 |
| clear loop and record copy through the cursor (`unrolled_clear_cursor_record_copy`) | 1735 |
| the stack bytes declared as the record (`stack_bytes_record_local`) | 992 |
| the `do { c = *s++; p++; *(p + 3) = c; } while (p < buf + 8);` fill as an index loop (`cursor_fill_do_while_indexed_for`) | 244 |
| the cursor set before the first store to the global (`global_cursor_set_first`) | 215 |
| `argument_home_slot`, `home_pointer_narrow_param`, `ido_frame_local_interleave`, `shadowed_local_switch_trim` | 0 |

The first four are decomp-repair rules (its PR #4277). The last four are families it had; `prove_chain.py` finds them by itself.

**Did not help:** the app's own library from the saved best (3545 -> 3045 at its cap of 400 judged variants, through
fences and a wrong store width); a separate counter for each loop (1434 where one shared counter is 244); the index loop
as the first edit of the saved best (4008).

One function. How IDO's unroller orders the stores is read off this target and its matched sibling, not off IDO's source.
