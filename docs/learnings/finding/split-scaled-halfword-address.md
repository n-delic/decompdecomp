---
title: Separate a scaled byte reload from its base-first halfword address
kind: finding
compiler: SN64 GCC 2.7.2 build 0001 with assembler 0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 749-instruction N64 menu handler stores a selection byte, reads that byte again, scales it by two, and passes a signed halfword from the indexed address to a callee. The target adds the saved base as the first operand of `addu`. The closest source combined the effective address with the reload and scale inside the call argument. It scored 5 with one linked operand-order difference and all 13 jump-table entries exact.

The source now separates the existing reload and scale from the effective address. This example uses made-up names and field offsets.

```c
scaled_index = M2C_FIELD(base, u8 *, -1) * 2;
indexed_address = base + scaled_index;
consume((s32) M2C_FIELD(indexed_address, s16 *, -0x20));
```

The judge moved from 5 to 0. The byte store, one byte reload, signed halfword read, and call stay in the original order. The standalone object and live match confirmed the full instruction body and all table destinations. The successful form uses a fresh address local because the original saved base remains a separate allocation quantity. Commuting the inline sum and casting the pointer to an integer both tied. Updating the base itself emitted base-first RTL but kept the output in that saved register and added a register difference. The direct inline expression already puts the scaled term first in initial RTL, so the scheduler cannot account for that operand order.

Compiler choice had an independent control. The same exact source scored 2100 with assembler 0001 because each of seven external double loads expanded into two `lwc1` instructions. Assembler 0004 emitted the seven original `ldc1` instructions. An earlier KMC test on the structured source also produced `ldc1`, but inserted four NOPs and missed all table addresses. The app applied the exact build 0001/assembler 0004 trial to this function after verifying the bytes. This is one verified function and a same-source profile comparison.

The predecessor source had two additional independent observations. Capturing the existing count word inside its comparison and widening the earlier unsigned-byte sample to a word local kept the original byte read ahead of an independent base adjustment. A narrow local delayed the first explicit zero extension, and combine moved the byte load to that later instruction. Qualifying the byte load kept the order and added a redundant mask. For another arm, the original guard rejected to a shared zero-return label. Writing the two positive checks as a short-circuit condition followed by a jump to that shared label reproduced the branch without duplicating the state store.
