---
title: KMC staged loader, flag globals read through address pointers and a record element pointer for call arguments
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 369-instruction staged scene loader in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). Four load
stages, each a few byte flags plus a slot index, declared as separate globals (a matched neighbour clears them with one
`lui $at` per store, so they are not one record). Each stage does `if (FLAG == 0) { ...; requestLoad(slot, k, &FLAG + 1, 0);
FLAG = 1; if (!(arg0 & 0xFF)) return 0; pollLoadDone(1); }` and `if (FLAG2 == 0) return 0; ... requestLoad(slot2, 0, &FLAG2 + 8, 0);`.
The target holds the flag's address in a register: `lui $s0; addiu $s0`, `lbu $v0, 0($s0)`, `addiu $a2, $s0, 1`,
`sb $v0, 0($s0)`, `addiu $a2, $s0, 8`; in the last stage the pointer lives in `$a2` itself (no call between test and use).
m2c's draft kept the symbol at every use (`&D_800E46B5 + 8`); the saved best was 3745 after 25 attempts.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge`, the function's own profile), confirmed with `compile_and_diff` (0).
- A clean rewrite from the target: early `return 0`/`return 1` instead of m2c's nested arms and gotos, the matched
  neighbour's `LoadSlot` record (`{ u8 rom; u8 b1; s8 active; u8 b3; s32 addr; s32 size; }`) for `gLoadSlots`, m2c's switch
  labels kept (`case 15:` with no body keeps the 16-entry jump table): 2806 with the flags as globals.
- Each stage's flag read, passed and stored through a `u8 *` local set just before the test (`p = &FLAG; if (*p == 0)
  { ... p + 1 ...; *p = 1; }`, `p = &FLAG2; if (*p == 0) return 0; ... p + 8`): 20 with one `p` for all four stages
  (the last stage then took `$s0`), 0 with its own pointer for the last stage (or one pointer per stage).
- `registerSlotTables(gLoadSlots[i].addr, gLoadSlots[i].b1)` as `slot = &gLoadSlots[i]; registerSlotTables(slot->addr,
  slot->b1);`: without it 780 (each member's offset folded into the symbol and the scaled index added twice), with it 0
  (`T + i * 12` once, `lw $a0, 4($v0); jal; lbu $a1, 1($v0)`). A block-local `__typeof__(gLoadSlots[i]) *` is also 0.

Library: decomp-repair rule `call_element_members_pointer` (#4443) writes the element pointer (780 -> 0 in one child).
`symbol_address_local` writes the flag pointers but stops at 1260 (2806 -> 1765 -> 1260): its 8-child cap is spent on
plain multi-use flag externs declared earlier, so the last two address-taken flags never get a child, and those two only
pay off together (505 and 755 alone, 0 together). On the repair list: rank address-taken symbols first and offer one
child for all of them.

Failed experiments that would otherwise be repeated:

- The saved best's single `u8 *p4 = &D_800E46B4` for the first stage only: 3745 (the draft's other shapes dominate).
- `prove_chain --families all --max-judged 0` from the 780 state: `call_table_base_local` 405, then nothing of 1205 children.

What is controlled evidence and what is one function:

One function. The element-pointer step was checked as a rule on the C before the fix (one child, 0) and on C without the
shape (no child).
