---
title: A table address in its own local, copied into the record cursor after the other cursors (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 release loop (81 instructions) over 13 records of 0x330 bytes, with a flag cursor, a float cursor, a record
cursor and a member cursor at +0xE4. gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, judged by the app. The target
forms the table's address in `$v0`, takes `addiu $s3, $v0, 0xE4` from it, sets the float cursor, and only then
`addu $s1, $v0, $zero`.

```c
p = D_802C4FB0;            base = D_802C4FB0;
q = p + 0xE4;       ->     q = base + 0xE4;
r = D_802899F0;            r = D_802899F0;
                           p = base;
```

115 -> 0. decomp-repair rule `base_copy_cursor_after_offset_cursor` (#4571).

Failed: typed record array indexed by the counter, 755; an entry pointer `&table[i]` or stepped, 991 and 1476;
`p = base;` before the other cursor's setup, 230; `q` from the symbol itself, 640; the exact C without `-g`, 420.

One function; the statement order is what the judge measured, not explained from the compiler's source.
