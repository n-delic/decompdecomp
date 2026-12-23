---
title: A volatile load stops reorg's forward fill of a call's delay slot (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
families: byte_extern_sign_extend_volatile, float_literal_store_triple_chain_kept_order
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu-state function of 740 instructions (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`) that spawns seven
models in a row, each `spawnSlot(findAssetIndexByName(name, 0, (s8) (gBankCount - 1), 1), pool, 1, -1, 0x40)`. cse
keeps the shared `0x40` in a saved register (`addiu $s2, $zero, 0x40` just before the first `jal spawnSlot`). A typed
rewrite was exact in every instruction but one: ours filled the delay slot of an argument-less `jal updateAnimGroups`
six calls earlier with that `li $s2, 0x40`, where the target has a `nop` there. The one-word shift also moved both
jump tables' case addresses (judge 320).

The first scheduler and sched2 both put the `li` right before its store, as in the target; reorg moved it. reorg.c
`fill_simple_delay_slots`, after the backward scan, scans *forward* from a call for a slot insn: it skips past later
calls and takes the first insn that neither references nor sets anything the skipped insns set (a call sets every
`call_used_regs` register, `$sp` included, so `addiu $s3, $sp, ..` is refused) and sets nothing they reference. A
constant load into a saved register reads nothing, so it qualifies however far away it is. But `insn_sets_resource_p`
goes through `resource_conflicts_p`, which reports a conflict whenever *either* resource set has `volatil`: once the scan
passes one volatile memory reference, every later candidate is refused.

The source change, and the measured result before and after (scores, the judge used):

`extern u8 gBankCount;` -> `extern volatile u8 gBankCount;` (the `lbu` of the first `findAssetIndexByName` argument
lies between the call and the `li`): 320 -> 0 with the app's judge, no other change. The library found it in one step
(`prove_chain --families all`: `byte_extern_sign_extend_volatile`).

Earlier steps of the same match (from m2c's draft, 14452): float prototypes from matched siblings for the rotation
callees, frame arrays sized to the 0xD8 frame, an early `return 0`, two real switches (18274); a word-typed name buffer
(the copy is `lw`, not `lwl/lwr`) and the zero stores as one chain so `0.0f` lives in `$f20` and is stored with `swc1`
(5641); the slot globals as address-named scalars plus a three-word array for the run the release loop walks, and the
chain nested in the target's store order (320).

Failed experiments that would otherwise be repeated:

- `do { } while (0)` fences around the call, the next statement, the camera block or the first spawn: 320 or 480.
  Unreferenced labels are deleted (jump.c) and user labels become notes, so a fence leaves no label to stop the scan.
- `s32 updateAnimGroups(void)`, an old-style `spawnSlot()`, an `s16` return, the asset index in a local: 320.
- The `0x40` in a local set just before the first call: 740 (it takes another register).

What is controlled evidence and what is one function:

The reorg rule is read from the compiler's own source (reorg.c `resource_conflicts_p`, `fill_simple_delay_slots`) and
measured on one function: only the qualifier changed, 320 -> 0. Also measured on the same function, for the chain: of
all 120 nest orders of `a = b = c = d = e = 0.0f`, exactly one is exact, the one whose innermost-first stores are in
the target's `swc1` order; the library's three-store chain rules stall at 90 (repair request 99d7).
