---
title: a select whose default only the branch's delay slot holds is a store in each arm (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's actor-state refresh (137 instructions; `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the
function's own profile). Its tail picks a byte for a field from a table flag:

```
lb    $v1, %lo(D_80151C0C)($v1)
addiu $v0, $zero, -0x1
bne   $v1, $v0, .L80099CFC
addiu $v0, $zero, 0x99      # delay slot: runs on both paths
addiu $v0, $zero, 0xFF
.L80099CFC:
sb    $v0, 0x18($s1)
```

The saved best (548, five agents, 41 attempts) had m2c's `if (row.mB == -1) { v = 0xFF; } field = v;` with `v` never
set on the other path: the draft had lost the 0x99. The rest of the diff followed from it: a saved register (`$s3`)
for `v` across the earlier call and a frame 8 bytes too large.

The source change, and the measured result before and after (scores, the judge used):

`if (row.mB == -1) { *(u8 *)(p + 0x18) = 0xFF; } else { *(u8 *)(p + 0x18) = 0x99; }`: the store in each arm. jump2
cross-jumps the two `sb` back into one after the label, and reorg puts the 0x99 in the `bne`'s slot. 548 -> 0
(`fast_judge.py`, confirmed with `setup.py try`: byte-identical).

decomp-repair rule `slot_default_store_arms` (PR #4191) reads D from the slot and writes the two stores (548 -> 300,
through the field's `s8 *` spelling). The existing `constant_store_unsigned` then turns the `s8` stores of 0xFF/0x99
(`li -1` / `li -0x67`) into `u8` ones (300 -> 0).

Failed experiments that would otherwise be repeated:

- `v = 0x99; if (c) { v = 0xFF; } field = v;`: 915.
- `if (c) { v = 0xFF; } else { v = 0x99; } field = v;` (either polarity): 915.
- `field = c ? 0xFF : 0x99;`: 815 (the store-flag select, `nor/sltiu/negu`).
- An earlier agent's note had the same three at 815 to 915 and blamed `$s3`. The local was the cause: written as a value
  it gets its own pseudo and a store-flag select. Only the stores in the arms leave nothing to select.

What is controlled evidence and what is one function:

One function. The per-arm store is the `conditional_store_arms` shape. What is new here is that the `else` value
exists only in the target's delay slot, so no source rewrite can recover it without reading the assembly.
