---
title: an inline ((u32) ~x >> 0x1F) bounds operand is (x >= 0), and m2c's reused temp splits (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 34-instruction N64 slot-callback dispatcher, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: read a slot's halfword
kind from a two-level table (`arg0 >> 10` picks the bank, `arg0 & 0x3FF` the 24-byte record), and if `0 <= kind - 1 <
count` call `table[kind - 1](arg0, arg1)`. The target's bounds test is branchless (`nor; srl 31; slt; and; beqz`), the
same as its sibling in docs/learnings/function/kmc-nonneg-shift-temp-inline-bounds-test.md. The saved best (530) already
had the sign test inline, but in m2c's spelling, and one m2c local `temp` for both the bank (`arg0 >> 0xA`) and the kind
(`temp_v0 - 1`):

```c
temp = arg0 >> 0xA;
temp_v0 = *(s16 *)(((arg0 & 0x3FF) * 0x18) + *(s32 *)(gSlotAuxTable + (temp * 8)) + 0x14);
temp = temp_v0 - 1;
if ((temp_v0 != 0) && ((temp < D_8012B7D0) & ((u32) ~temp >> 0x1F))) {
```

The source change, and the measured result before and after (scores, the judge used):

1. `((u32) ~temp >> 0x1F)` written `(temp >= 0)`: 530 -> 10 (the `beqz`/`bltz` pair becomes `nor/srl/slt/and`). Only
   `$v0`/`$a0` on the `sra` were left.
2. The bank in a local of its own (`bank = arg0 >> 0xA;`, `temp` kept for the kind): 10 -> 0. Inlining the shift
   instead (`gSlotAuxTable + ((arg0 >> 0xA) * 8)`) gets the registers but swaps `sra`/`andi`: 60.

Judge: the app's through `fast_judge.py`, then `setup.py try` (matched, 34 instructions).

Library: the library had no child for step 1 (`prove_chain --families all`, 0 of 232 children improved on 530), so
decomp-repair rule `nonneg_shift_test_inline` gained a site for the inline operand (PR #4183); its child is the hand
step exactly. Step 2 is `reused_temp_split` (`prove_chain` from the 10: one child, 0).

Failed experiments that would otherwise be repeated:

- the shift inlined at its use instead of a `bank` local: 60 (order rows).
- adding the sum's terms the other way round (`*(s32 *)(...) + (arg0 & 0x3FF) * 0x18`) with the shift inlined: 60.

What is controlled evidence and what is one function:

One function; the step-1 rewrite agrees with its sibling's entry (the local form), so two functions in one game.
