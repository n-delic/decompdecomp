---
title: a {pointer, count} table pair on neighbouring symbols, walked as T[g].count / T[g].p[i] in for loops, gives the loop-test reload and the frame's 8 bytes (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's load-slot relocation routine, 167 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
function's own profile, unchanged). It gives a 12-byte load slot a bank number from a byte counter if it has none, sets
flags from the player count, then adds the slot's block address to every pointer in three tables chosen by the slot's
group: a pool table (records of a count and up to four 12-byte sub-entries; a nested loop, a call per sub-entry), an
item table (0x20-byte records) and an entry table (0x18-byte records).

The symbols come in pairs 4 bytes apart (`gPoolBlockTable` / `D_8014AA5C`, and two more), so each table is an array of
`{pointer; count}` records with stride 8, indexed by the group. m2c read them as `*(s32 *)(T + g*8)` and
`*(s32 *)(D_count + g*8)` with guarded do/while loops over byte offsets. Every loop test of the target is
`move $v0, $sN; lui $at, %hi(T); addu $at, $at, $v0; lw $v0, %lo(T+4)($at)`, and the frame is 0x60, 8 bytes more than
any byte-offset spelling gives.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`); the match is recorded by the app (0).
1. From m2c's draft (2268), hand edits that were each small: the right call arities, the bank counter declared volatile
   with a discarded read after its increment (1983), the u8 group local as `s32` holding `(u8)` (1597), and a dead
   guard compare that added the frame's 8 bytes (1415). prove_chain `--max-judged 0` then took it to 615 and stalled.
2. The three tables as typed record arrays walked with plain for loops, the rest kept:
   ```c
   typedef struct { SlotGroupRec *groups; s32 count; } PoolTable;   /* the same for items and entries */
   for (i = 0; i < gPoolBlockTable[group].count; i++)
       for (j = 0; j < gPoolBlockTable[group].groups[i].count; j++) {
           gPoolBlockTable[group].groups[i].sub[j].data += block;
           func(gPoolBlockTable[group].groups[i].sub[j].data, block, -1, D != 0, flags);
       }
   ```
   615 -> 120. The loop-test reload and the 8 frame bytes come from these accesses, so the dead guard compare of
   step 1 is no longer needed (it is not in the match).
3. The 12-byte load slots as a record array too (`LoadSlot gLoadSlots[]`, `.group` an `s8` at +1, `.block` at +4) in place
   of byte offsets on two symbols: **0**. From step 2 the current decomp-repair reaches 0 by itself as well
   (`dead_backedge_label`, `const_mul_shift_factor`, `table_index_add_in_place`).

In the match each of the small edits is still needed. Undoing one at a time: the discarded read 225, the volatile 225,
the `(u8)` widening 200, `flags |= 8` written back into the call (`flags | 8`) 215. `(void)gBankIndex;` scores the
same 0 as the `if (gBankIndex >= 16) { }` the submitted source has.

Failed experiments that would otherwise be repeated:

On the byte-offset form (615 and before): single index variables shared by the loops (1632, 1450), narrower index and
group types, volatile counts, inline accessor functions, statement expressions, `-g`, `-fno-strength-reduce`, other
`-O` levels and the SN 2.7.2 builds (3515 and worse). A for-loop rewrite that kept byte offsets on the symbols was much
worse (6425, 9407): the loop shape alone is not it, the record member access is.

What is controlled evidence and what is one function:

Controlled: another KMC GCC 2.7.2 game's function with the same loop-test idiom matched exactly with
`typedef struct { s32 n; R *p; } Tab; for (i = 0; i < gTab[a].n; i++) gTab[a].p[i].f = 1;`, while the same loop
written as `if`/`do`, or through a pointer local `Tab *t = &gTab[a]`, did not. A `while` loop and an unsigned `i` gave it
too. The rest is one function. Library: decomp-repair #4333 adds the small steps as rules
(postinc_store_dead_volatile_reread, byte_local_widened_masked_assign, or_flag_argument_hoisted_compound); the table
rewrite is repair request 1797940102-87fd.
