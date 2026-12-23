---
title: A table bit test built at -O1 reads the entry twice, and m2c's shifted byte index hides the subscript
kind: finding
compiler: old_agbcc -O1
evidence: verified
date: 2026-12-23
---

A 19-instruction GBA leaf tests whether all of a table entry's bits are set in a record's halfword and returns -1 or 0.
`old_agbcc -mthumb-interwork -O1` for this function only (the project default is -O2). The target reads the entry twice
(`ldrh`, `ands`, `adds r0, r2, #0`, `ldrh` again, `cmp`).

The source that matched:

```c
extern u16 D_08022712[];
s32 f(u8 *p, u8 i) {
    if ((D_08022712[i] & *(u16 *)(p + 0xE4)) == D_08022712[i])
        return -1;
    return 0;
}
```

Measured with the app's judge: that source 0 at -O1 and 720 at -O2 (with an `else`); the same test written on the literal
address, `*(u16 *)(0x08022712 + i * 2)`, 210 at -O1. From m2c's form (`t = (u32) (x << 0x18);`, `(t >> 0x17)`, `s32 x`),
decomp-repair's `local_index_inline` reaches 210, `thumb_shifted_narrow_index` (the rule added for it) 60, then
`temporary_hoist` 0 (prove_chain, -O1).

Failed: under -O2 the plain, volatile and staged-local spellings scored 430-1135.

One function: controlled for the spellings above, not a rule about which functions were built at -O1.
