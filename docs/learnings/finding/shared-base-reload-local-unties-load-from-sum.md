---
title: A base pointer reloaded at every store, set in one local shared by the sites, frees its register from the sum's
kind: finding
compiler: sn-n64-272-0004 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

## Symptom

A 48-instruction N64 menu-colour loop: for each 0x34-byte record it stores four `u8` colour fields, reloading the
record list (`lw $v0, 8($a0); addu $v0, $a1, $v0; sb ...`) before every store. The best stood at 25 after 40 attempts
with every instruction right and five register rows, all in the arm that also tests a flag of the record:

```
target                      ours
addu  $v1, $a1, $v0         addu  $v0, $a1, $v0
lhu   $v0, 0($v1)           lhu   $v1, 0($v0)
andi  $v0, $v0, 1           andi  $v1, $v1, 1
beqz  $v0, ...              beqz  $v1, ...
sb    $zero, 0x20($v1)      sb    $zero, 0x20($v0)
```

## Source change and measured result

One local, set again before each statement that indexes the list, in place of the load written inside the expression:

```c
/* 25 */ c->items[i].r = 0x64;              c->items[i].g = 0xFF; ...    p = &c->items[i]; p->r = 0; if (p->flags & 1)
/*  0 */ it = c->items; it[i].r = 0x64;     it = c->items; it[i].g = 0xFF; ...
         it = c->items; it[i].r = 0; if (it[i].flags & 1) ...
```

25 -> 0 in the isolated judge, and byte-identical in the app. The same single edit on the machine draft (its
`M2C_FIELD(arg0, s32 *, 8)` loads through one `s32` local) is also 25 -> 0, with or without the draft's own pointer
temporary for the sum.

## Why (read from the `-dl -dg` dumps)

- Load in place: the load and the sum are two pseudos of one block. The load dies in the sum, so local-alloc ties them,
  they share a register, and their joined references rank above the flag's: sum in `$v0`, flag in `$v1`.
- Load in the shared local: that local is set in several blocks, so it is a global pseudo and local-alloc has nothing to tie. The sum
  alone ranks below the flag, so the flag takes `$v0` and the sum `$v1`; global.c then gives the local `$v0`, which is
  free at each load.

The ranking step is inferred from GCC 2.7.2's rule (`floor_log2(refs) * refs / life`) and fits both dumps; SN's own
source is not public.

The symptom to look for: a value read through a pointer sum has the sum's register and the reverse, while the base loaded
just before the sum is in the *value's* register in the target.

## Failed experiments

- Every spelling of the sum, the flag's type and the flag read into a local first: 25, identical instructions.
- Only two of the sites through the shared local (the flag arm's and one other): 20.
- The struct source with all sites through the local but the record pointer `p` kept: 80. Written out (`it[i]`): 0.
- One pointer local shared by two arms' sums instead: 10 (that arm's sum moves to `$v1` too).
- The flag read in a `do { } while (0)` before the store, or `-fno-schedule-insns`: 10 (the flag gets `$v0`, but the
  load is still tied to the sum, both in `$v1`).
- SN 2.7.2 builds 0006 and SN 2.8.1: 25, the same rows; build 0001 and KMC 2.7.2: 240.

## Automation and scope

decomp-repair family `shared_base_reload_local`: every statement that loads one field as the base of an address goes
through one new local, as one child, plus a child with the pointer temporary written out. All 706 children the library
offered before it left the function at 25. Evidence is one function.
