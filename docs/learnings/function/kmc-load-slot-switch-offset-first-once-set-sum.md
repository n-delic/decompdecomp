---
title: A slot switch: byte offset first through a record view, the sum set once, the save stored before the overwrite (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 load-slot activator (33 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile). It sets the current slot and saves the pool's three pointers to globals. It then points the pool at the
slot's 12-byte record: the address at +4 and the address plus the size at +8. The target computes the whole
`i * 12` first (`sll; addu; sll`). It then loads the old alloc pointer, the record's address, the top, the last block
and the size, in that order, with the saved values in `$a1`, `$a2`, `$a3`. The m2c draft
(`t = i * 3; o = G; v = *(&D_X + t); ... v += *(&D_Y + t); G1 = v; G2 = v;`) was 100 after 31 attempts by 5 agents.
In the draft, the table load came before the old alloc pointer's load.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`), confirmed by the app's `compile_and_diff` (byte-identical, linked). On the
record-typed spelling (`LoadSlot gLoadSlots[]`, 100 like the draft):

| edit | alone | with the others |
|---|---|---|
| byte offset local first, `off = slot * sizeof(LoadSlot)`, read as `((LoadSlot *)((u8 *)gLoadSlots + off))->addr` | 100 | offset + sum 45 |
| the sum in its own local, `end = addr + size` (not `addr += size`) | 435 | sum + swap 435 |
| `D_800E46DC = oldAlloc;` written before `gPoolAllocPtr = addr;` | 100 | offset + swap 100 |
| all three | | **0** |

From the draft, a one-member view `typedef struct { s32 w; } RepairWordView;` over the m2c symbols works the same way,
with the sum as a block-scoped local, and it is exact too. The decomp-repair rule `parallel_word_slot_switch` (#4053)
writes that rewrite as one child.

Why, read in `gcc-2.7.2-kmc-source`:
- sched.c `adjust_priority`: an insn whose destination is live and set once (`birthing_insn_p`) is raised to the
  ready list's top priority. `rank_for_schedule` then breaks ties by class and `INSN_LUID`. In the backward pass, the
  higher LUID is placed later. `addr += size` makes the table load's register set twice, so it is not raised and the
  boosted save load passes it. Once both loads are boosted, the index chain must have lower LUIDs than the save load,
  or the save load lands above the `sll`s. A byte-offset local assigned first does that; a `* 3` index local does
  not, because the `<< 2` is made at the use (105).
- A record member read through a varying address is MEM_IN_STRUCT_P, so it cannot alias the scalar global stores.
  Written as `M2C_FIELD`/byte casts, the second table read sinks below the stores (1280).
- local-alloc `qty_compare`: `floor_log2 (refs) * refs / life`, over the first scheduler's order. With the save store
  after the overwrite, the old alloc pointer lives one insn longer than the top and last pointers, so it ranks last
  and takes `$a3`. Stored first, it ranks with them and the target's `$a1/$a2/$a3` follow. The second scheduler then
  gives the target's store order.

Failed experiments that would otherwise be repeated:

prove_chain (all families, 400 judged of 763 children) found nothing from 100. A 120-order grid of the draft's
loads and first store left the score at 100 every time. Other spellings: natural "save, then switch" C with no
locals (1835-2445), a slot pointer local `LoadSlot *s = &gLoadSlots[slot]` (1145, 1190), `gLoadSlots[i]` with
`i = slot` (435), and `D_800E4584[i]` with `i = slot * 3` first (105). The library's `accumulate_separate_dest`
writes the sum back into the same local (105). `table_record_subscripts` drops the offset local (1055).

What is controlled evidence and what is one function:

One function. The three-edit table and the source reading are controlled on it. The rule is gated on the target
loading the saved global right before the table.
