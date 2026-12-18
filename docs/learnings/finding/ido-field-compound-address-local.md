---
title: IDO 7.1 field compound assignment address local
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
---

## Symptom & compiler

Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (`aero-fighters-assaul`, `func_802C66AC`, 48 insns, heap free-list coalesce).

When a guarded block updates a struct field in place (`b->prev->size += b->size + sizeof(Blk);`), IDO emits `lw`/`sw` at offset `4($a0)` off the base pointer, while the target materializes `addiu $v1, $a1, 4` ahead of the guard branch (`beqz $t5`) and performs `lw $t6, 0($v1)` / `sw $t9, 0($v1)`. Because `$v1` is taken by the field pointer, the surrounding live pointers shift from `$v1`/`$a0` to `$a0`/`$a1`.

Hypothesis (IDO source is unavailable): taking `&b->prev->size` into a local pointer forces IDO to materialize the field address in a register and hoist it above the `used != 0` branch.

## Source change & measured result

Judge: `fast_judge.py` and app `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

- Saved historical best (m2c draft): score 510 (historical 270).
- Clean typed `Blk` struct without `n`/`p` locals (`b->prev->size += b->size + sizeof(Blk);`): score **465** (13 regalloc, 2 operand, 1 missing `addiu $v1, $a1, 4`).
- Extracting the field's lvalue address into a local pointer (`u32 *ps = &b->prev->size; *ps += b->size + sizeof(Blk);` or block-scoped `{ u32 *fp0 = &b->prev->size; *fp0 += b->size + sizeof(Blk); }`): score **0** (48/48 instructions exact match).
- Automated by Rust-only `decomp-repair` family `field_compound_address_local` (RetroReversing/decomp-repair#3645): `decomprepair propose cand1.c --function func_802C66AC --only field_compound_address_local` reproduces **465 -> 0**.

## Failed experiments

- Keeping `n = b->next` and `p = b->prev` locals prevents IDO from reloading `b->prev` and `b->next` after the size store (scores 510–1100).
- Declaring `u32 *ps = &b->prev->size;` *before* `if (b->prev->used != 0)`: score **30** (close, but keeps the guard branch shape slightly different).
- Writing `b->prev->size = b->prev->size + b->size + sizeof(Blk);`, `*(u32 *)((u8 *)b->prev + 4) += ...`, swapping addend order, changing `u32` to `s32`, or splitting `+=` into two statements: score 465 or 790 (no `addiu $v1, $a1, 4`).

## Scope of evidence

Controlled single-edit before/after (465 -> 0) on one function (`aero-fighters-assaul` `func_802C66AC`), verified both by hand and through `decomprepair propose --only field_compound_address_local`.
