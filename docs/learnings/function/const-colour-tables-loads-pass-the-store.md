---
title: A table read whose loads the target schedules above an earlier store is a const table (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

An N64 save-record initialiser of 107 instructions loops 21 times. Each pass sets a flag bit through a `switch`, packs two
RGBA5551 colours from two byte tables into a record's two halfwords, copies one byte from a third table, then calls a
checksum routine and a dirty-range routine. The target loads all six colour bytes (`lui; addu; lbu` each) before any
arithmetic, then stores both halfwords. Every source that wrote the packed value straight into the record loaded the
second colour's bytes *after* the first store:

```
lbu a; lbu b; lbu c; (pack) sh 0x536; lbu d; lbu e; lbu f; (pack) sh 0x538   <- ours, 2065
lbu a; lbu b; lbu c; lbu d; lbu e; lbu f; (pack) (pack) sh 0x536; sh 0x538   <- target
```

Holding the packed values (or the bytes) in locals fixed the load order. But the target's prologue order for the loop's
reduced givs (record offset, table offset, byte index, store base) and the register allocation inside the block then
never came right: 380, then 110 with the store base named before the reads.

## Why

GCC 2.7.2 `sched.c` `true_dependence(mem, x)` returns 0 at once when the load `x` is `RTX_UNCHANGING_P` and the store
is not. Only a read-only object sets that flag on the load: a table declared `const`. A `const` cast at the read does
not (`((const u8 (*)[4]) T)[i]` scored 9354). Without it, a table read through a varying index conflicts with the
record store (`memrefs_conflict_p` cannot tell a symbol-based address from a register-based one), so the first
scheduler keeps it below the store. With the table `const`, the second colour's loads move above the first store, and
the inline store keeps what only it gives: GCC expands an assignment's left-hand address before its right-hand side, so
loop.c meets the record giv before `i + 21` and emits its inits in the target's order (they come out in reverse
order of discovery).

The third table (the one byte copied after the colours) is not `const`: declared `const`, its load hoists too (890).

## Source change and measured result

```c
/* 2065: index forms, GPACK inline in each store */
extern u8 D_800DC0D0[][4];
...
arg0->recs[i].c0 = ((T0[i + 21][0] << 8) & 0xF800) | ((T0[i + 21][1] << 3) & 0x7C0) | ((T0[i + 21][2] >> 2) & 0x3E) | 1;
arg0->recs[i].c1 = ((T1[i + 21][0] << 8) & 0xF800) | ((T1[i + 21][1] << 3) & 0x7C0) | ((T1[i + 21][2] >> 2) & 0x3E) | 1;
arg0->recs[i].v = B[i + 21];

/* 0: the second colour table declared const (the first may be const or not) */
extern const u8 D_800DC0D0[][4];
```

The whole path, isolated judge (`fast_judge.py`, equal to the app's), from the saved best at 1605:
1. The case sets read from the jump table (the best had them inverted; the score doesn't change, the table data then
   agrees).
2. `updateSaveChecksum(rec, 7)`: the target loads `$a1 = 7` for the first call too (1625).
3. Index forms for loop.c's four steppers: a record array at 0x534, `u8 T[][4]` tables read at `[i + 21]` (3515
   alone, 1270 with the bytes in locals, 380 with the packed values in locals, 110 with a byte base `q = arg0 + i * 8`
   named first).
4. GPACK inline in each store, with the tables plain: 2065. With `const` on the second colour table: 0.

`GPACK_RGBA5551`'s own `& 0xF800` and `<< 3` compile the same as m2c's `& ~0x7FF` and `* 8`.

## Failed experiments that would otherwise be repeated

- Grids over the load statements' order, the packed locals' types (`s16`/`u16` the same, `s32`/`u32` worse) and
  declaration order: all normalised away.
- A record pointer `Rec *r = &arg0->recs[i];` or `s16 *dst = &...c0`: the pointer becomes the record-offset giv and
  the stores move off the base register (1170, 2050).
- All six bytes read inside a comma expression in the first store's right-hand side: 210 (the prologue's right, the
  allocation isn't, and the spelling is no one's).
- Word-sized byte locals: `sra` for `>> 2` (s32), or `andi 0xF800` in place of the target's `and` with a `-0x800`
  register (u32).

## Controlled and one-function evidence

One function, one exact match; the rule in sched.c is read from the compiler's source and confirmed by the 2065 -> 0
step changing nothing else. decomp-repair rule `const_extern_read_table` (PR #4280) offers one child per read-only
extern table (its child for the second colour table is the 0 above); the index-form step is on the repair list.
