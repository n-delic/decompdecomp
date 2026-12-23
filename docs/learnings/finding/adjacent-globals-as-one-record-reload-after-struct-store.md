---
title: adjacent globals declared as one record are reloaded after stores through a struct pointer
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 530-instruction N64 racing-game update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile)
loops over racers, finds the nearest track point, and updates fields of a per-racer record through a pointer
(`rec->flag = 1`, `rec->len += table[seg].length`). At 535 the only differences were two loads of scalar globals that
the target makes again and ours reused:
- the bound of `for (k = 0; k < slotCount; k++)`: the target loads `slotCount` for the entry test and again for the
  loop (`lui t0; lbu t0`), ours copies it (`move t0, v1`), because cse2 merged the loop's hoisted load with the
  copied entry test's load;
- `if (x < marker) end = count; else end = x; for (seg = marker; seg < end; seg++)`: the target reloads `marker`
  in the then-arm (reorg moves the join's first load into the arm's delay slot), ours has none because cse2 replaced
  the join's load with the condition's.
Both loads come after stores through the record pointer.

The source change, and the measured result before and after (scores, the judge used):

The globals are neighbours in memory (each symbol's address checked against the symbol list). Declaring them as one
record based at the lowest symbol, padding included and every use rewritten as `G.field` or `G.arr[i].field`, made both
reloads appear (fast_judge, then the app's linked judge):
- `u16 count; Vec3s *points; u8 slotCount; T *slots;` at +0/+4/+8/+0xC (four externs into one): 535 -> 210;
- `s16 marker` +0, `u16 count` +4, then a 0x50-byte segment record array at +8 whose `s16 start` (+0x22) and
  `f32 length` (+0x4C) had been a `s16 table[][0x28]` symbol and a `D_<addr>[].length` symbol: 210 -> 0, matched
  in the app.

Why: a member of a record is a MEM_IN_STRUCT memory reference, and GCC 2.7.2's alias rule (`true_dependence`, see
"block weight scopes, frame view defines and the struct/scalar alias rule") lets a store through a varying struct
address clobber an in-struct reference but never a plain scalar global at a fixed address. As scalars the loads
survive the record stores and cse reuses them; as record members the stores invalidate them and each use loads again.
So when a GCC 2.7.2 target reloads a global after a store through a struct pointer, check whether the global is part
of a larger record at a lower symbol.

Failed experiments that would otherwise be repeated:

- A one-member box around only the reloaded global (`struct { s16 v; } marker`): no change (210). The merge into the
  record whose other members are also read in the function is what matched.
- Spelling the bound or the test differently: `(s32)`/`(u32)` casts on the u8 bound, `!=`, `>`, `>=` with arms
  swapped, a ternary, `seg` set in both arms, `end` assigned before the test (535 to 983, none removed the reuse).
- `-fno-rerun-cse-after-loop` gets part of it (535 -> 320), confirming cse2, but the profile is the function's own and
  was kept.

What is controlled evidence and what is one function:

One function, matched; each of the two record merges was measured alone on the same base (535 -> 210 -> 0). The
alias explanation is from the RTL dumps (`.cse` keeps the join's load, `.cse2` replaces it) and GCC 2.7.2's alias
rule, not a separate controlled test. Queued as a repair (it needs the symbol addresses, so it is not a JSON rule).
