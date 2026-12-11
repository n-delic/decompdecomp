---
title: SN GCC 2.7.2 can retain a captured display-list pointer with post-increment
kind: finding
compiler: SN GCC 2.7.2
evidence: observation
date: 2026-12-11
---

An N64 drawing routine had three analogous texture packet writes. Two
used post-increment on a typed graphics cursor. Their compiler dumps kept
separate quantities for the increment base and the pointer carried into the
packet writes. The third used an explicit cursor capture and advance. Its
dump allocated one quantity for both uses and omitted the target's move.

```c
packet = (s32 *)cursor++;
```

Applying that shape to the third packet restored the missing copy and both
branch displacements downstream. The exact local ROM judge improved from
205 to 95 under
`sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`, and from
2315 to 2205 under the project's unchanged 0001 assembler profile. Moving
declarations, staging address bits and changing local scopes at the first
packet had no effect on the third packet's copy.

The source declared the cursor as `Gfx *` and used a self-referential
macro to access that same pointer object through a volatile lvalue.
Both spellings load and store the cursor once. The Rust repair declines
shadowing and other cursor macros, which can have different evaluation
behavior. The scores and register observations concern one routine.
