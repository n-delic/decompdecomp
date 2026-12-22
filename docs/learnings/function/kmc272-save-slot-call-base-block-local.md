---
title: KMC GCC 2.7.2 call argument with a symbol base in a block-local pointer set once
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's save routine, 148 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. Twice, under an
`if (slot[k] != -1)` guard, it copies a 0x5DC-byte player record into a save slot and marks that range:
`saveSlotBuffers + 0x5A0 + slot * 0x2300 + index * 0x5DC`, the copy a `movstrsi` loop (four words a pass up to
`+ 0x5D0`, then three tail words). It ends with `for (i = 0; i < 4; i++) f(i);`. After the copy the target reloads the slot
and index globals for the call's argument, loading the slot, then `addiu $a1, $zero, 0x5DC`, then
`lui/addiu $a0, %hi/%lo(saveSlotBuffers + 0x5A0)`, then the slot's product, with the index's `lh` into `$v1` only after
the slot's last use.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), confirmed by `compile_and_diff`:
- m2c's word-copy loops written as record assignments, `*(Rec *)((u8 *)&saveSlotBuffers[s].recs[0] + i * 0x5DC) = src[k];`
  (a `Slot` record of `u8 hdr[0x5A0]; Rec recs[5]; u8 pad[0x14];`), and the call as `f((s32)&saveSlotBuffers[s].recs[i], 0x5DC)`:
  3800 -> 1010. The copy's destination must be spelled that way: `(u8 *)saveSlotBuffers + 0x5A0 + (i * 0x5DC + s * 0x2300)` gave
  3015, and the struct subscript `saveSlotBuffers[s].recs[i]` 3830.
- Every remaining row was the call's argument: the base's `lui/addiu` came after the slot product, and the index's `lh` was
  hoisted into `$a2`. The fix is a pointer local holding the base, set once in a block just before the call:
  `{ char *base; base = (char *)saveSlotBuffers[0].recs; f((s32)(base + s * sizeof(Slot) + i * sizeof(Rec)), 0x5DC); }`: 1010 -> 0.
- Why (sched.c): the first scheduler breaks priority ties by insn order. `adjust_priority` raises an insn's priority only when
  `birthing_insn_p` holds, which needs a pseudo with `reg_n_sets == 1`. Folded into the sum, the base is emitted after the
  slot product and loses the tie to the index load. Held in a local set once, it loads right after the slot and `$a1`.
- From m2c's draft the library now gets there: 4880 -> 3778 (`m2c_block_move_source_first_struct_copy`) -> 2233
  (`commuted_factor_sites`) -> 1585 (`callee_arity_trim`) -> 120 (`call_symbol_base_block_local`) -> 0 (`delay_slot_duplicate`).
  decomp-repair #4449 added the two rules.

Failed experiments that would otherwise be repeated:

- One function-wide `base` set in both blocks: 160. Set twice, it is no longer a birthing pseudo, and the `$a1` constant then
  follows the base.
- A base set before the copy: 1220. One pointer for the whole function: 2115 (it lives in a saved register).
- Every pure spelling of the call's sum (cast orders, `sizeof`, scalar externs, `void *` or old-style prototypes, a slot
  pointer local, an index local, a `Slot *` local): 1010, or worse. `fold` always moves the symbolic base to the end of the sum.
- `volatile` on the slot or index globals: 2480 and 4760.
- SN GCC 2.7.2 builds 0001, 0004 and 0006 under `-G0`/`-G8`, `-mips2`/`-mips3`: 1330 to 3135, all worse than KMC.
- prove_chain with every family from the 1010 source: none of 102 children improved.

What is controlled evidence and what is one function:

One function, two identical blocks. The sched.c mechanism was read from the dumps (`passes.py --save`: the sched1 order
of the base, the `$a1` constant and the index load) and from the reconstructed source. It is not yet controlled on another
function.
