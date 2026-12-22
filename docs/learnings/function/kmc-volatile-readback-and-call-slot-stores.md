---
title: A field the target reloads after storing it, and plain globals stored in call slots, were volatile (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 frame-timing setter (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It picks a float frame time
from the TV type, stores it to a field of a global record, copies it to a time global, and then copies that global to a
third one between `osSetIntMask(1)` and the call that restores the mask. The m2c draft scored 530, and none of the
library's 182 children improved it. The target is:

    lui $at, %hi(G + 0x40); swc1 $fv0, %lo(G + 0x40)($at)
    lui $at, %hi(G + 0x40); lwc1 $fv0, %lo(G + 0x40)($at)      # the field read back
    addiu $a0, $zero, 1; lui $at, %hi(T); jal osSetIntMask; swc1 $fv0, %lo(T)($at)
    lui $at, %hi(T); lwc1 $fv0, %lo(T)($at); move $a0, $v0
    lui $at, %hi(D); jal osSetIntMask; swc1 $fv0, %lo(D)($at)

The source change, and the measured result before and after (scores, the judge used):

Four edits. The scores below are from fast_judge, which agrees with the app's judge. The last source was exact in the app.

1. The field is written and read through a volatile member of a struct cast:
   `((struct { char pad[0x40]; volatile f32 f; } *)&G)->f = t; T = (same)->f;`. 530 -> 240. With a plain field, cse
   forwards the stored value and the reload disappears.
2. `T` is declared `extern volatile f32`. 240 -> 120. Its store sits in the first `jal`'s slot with its `lui` above the
   call, which is the same reorg fact as `kmc-volatile-store-keeps-call-slot-for-gas.md`: the backward scan stops at a
   volatile store, so the argument's `addiu $a0` stays above it.
3. and 4. `D = T;` moves from after the second call to before it (`mask = osSetIntMask(1); D = T; osSetIntMask(mask);`),
   and `D` is declared volatile. 120 -> 0. They only work together: the move alone gives 180 (reorg puts the
   `move $a0, $v0` in the slot), and the declaration alone changes nothing.

Ablation over (field volatile, D store moved, D volatile, T volatile): 0000 530, 0100 650, 0110 470, 1000 240,
1001 120, 1100 360, 1101 180, 1110 180, 1111 0.

decomp-repair rules `field_store_readback_volatile_member` (edit 1) and `call_slot_extern_volatile_store` (edits 2 to 4
in one child: the declarations and the move) were merged in PR #4184. On the m2c draft they chain 530 -> 240 -> 0.

Failed experiments that would otherwise be repeated:

- `*(volatile f32 *)(G + 0x40)` for the field: 1165. The address is built in a register (`addiu $v0; swc1 ($v0);
  lwc1 ($v0)`). Only a volatile member keeps the `lui $at` / `%lo` form. The existing `store_reload_volatile` module
  writes the pointer-cast form, and it does not take m2c's `M2C_FIELD(...)` lvalue at all.
- A volatile read after a plain store: 1225.
- `T = field = t;` (a chained assignment) with a plain field: 650. GCC's re-read of the assigned lvalue is folded by cse.

What is controlled evidence and what is one function:

This is one function. The call-slot rule is the reorg.c `resource_conflicts_p` behaviour already recorded for offset
stores. That a plain global is the same case is measured here, not traced. The source is plausible as written: the
time globals are shared with an interrupt handler, which is why the copy sits inside an interrupt-masked section.
