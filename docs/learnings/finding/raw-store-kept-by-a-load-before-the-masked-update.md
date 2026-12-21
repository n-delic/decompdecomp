---
title: A global stored raw and then masked was published first, with another load before the update
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-21
---

A 131-instruction N64 save-record loader copies fields from a stack buffer to globals. Its target stores one word twice,
from one register:

```
lw   $v1, 0x64($sp)
sw   $a0, %lo(other)($v0)
addiu $v0, $zero, -0x13c0
sw   $v1, %lo(flags)($a1)
and  $v1, $v1, $v0
ori  $v1, $v1, 0x40
sw   $v1, %lo(flags)($a1)
```

The best attempt had `other = buf.other; flags = (buf.flags & ~0x13BF) | 0x40;`: the first `sw` was missing, and `buf.other` was
loaded late into `$v1` where the target loads it early into `$a0`. The source is

```c
flags = buf.flags;
other = buf.other;
flags = (flags & ~0x13BF) | 0x40;
```

Scores (the app's judge, standalone):

- one statement: 351
- `flags = buf.flags;` directly before the update: still 351, the raw store is gone from the output
- `flags = buf.flags;` with `other = buf.other;` between it and the update: 20, and the early load is right too

Why: GCC 2.x's flow pass deletes a store that a later store to the same place overwrites when no memory read stands between them
(`last_mem_set` in flow.c; read there for an earlier entry, not traced again here). The load for `other` is that read.
So a missing first store is one symptom with the early load, not two: look for the absent `sw` before moving the load's
statement. Moving that statement alone, or giving its value a local, scored 610 to 1280.

The last 20 points were two swapped `lui` rows: a record type cast off a scalar's address
(`((struct { ... } *)&table)[gIndex].m`) became a declared record array (`extern Rec table[]; table[gIndex].m`), 20 -> 0.
Under build 0004 the exact source scores 2685.

Repairs: decomp-repair rule `masked_word_publish_split` (#3927) makes the first step; the array declaration is on the
repair list as a wider `cast_scalar_global_array_decl`.
