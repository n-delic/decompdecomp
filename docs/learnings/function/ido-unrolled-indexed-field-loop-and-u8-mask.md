---
title: IDO peeled 4x-unrolled indexed pointer-field loop and redundant u8 mask
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function and compiler

`func_802CA21C` (57 instructions, leaf, `aero-fighters-assaul`) under
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The function initializes fields of a struct pointer (`arg0`), stores pointers to three
globals (`D_8032700C`, `D_80327054`, `D_8032709C`), zeroes 13 bytes through the pointer
field `arg0->f28` (`&D_80327054`), and copies five bytes from `D_80348B50` and
`D_8032AA8C` into `arg0->f28[0..4]`.

Under IDO 7.1 `-O2`, the 13-iteration `for (i = 0; i < 13; i++) arg0->f28[i] = 0;` loop
is peeled by 1 (`13 % 4 == 1`, reusing the `$t9 = &D_80327054` register for `sb $zero, 0($t9)`)
and unrolled 4x from `i = 1` to `0xD`. `m2c` decompiled the peeled store as `D_80327054 = 0;`
followed by a 4x-unrolled `do { ... } while (var_v0 != 0xD);` loop.

## Source change and measured results

Isolated exact judge (`fast_judge.py`) and live app (`compile_and_diff`), starting from
the saved best (`best.c`, score 510):

1. **Field read-back delta** (`u8_field_store_readback_delta`, existing):
   `*((u8 *) (((char *) arg0) + 0x32)) = *((u8 *) (((char *) arg0) + 0x19)) - 1;`
   -> **510 -> 460** (recovers `addiu $t1, $zero, 8` and `addiu $t2, $t1, -1`).
2. **Re-roll peeled + 4x-unrolled indexed pointer-field loop** (`ido_unrolled_indexed_field_loop`,
   `RetroReversing/decomp-repair#3749`):
   replace `D_80327054 = 0; var_v0 = 1; do { ... var_v0 += 4; ... } while (var_v0 != 0xD);`
   with `for (var_v0 = 0; var_v0 < 0xD; var_v0++) { (*((s8 **) (((char *) arg0) + 0x28)))[var_v0] = 0; }`
   -> **460 -> 85** (alone from `best.c`: 510 -> 440).
3. **Drop redundant `& 0xFF` on `u8` dereference** (`redundant_unsigned_deref_mask`,
   `RetroReversing/decomp-repair#3749`):
   `((*((u8 *) (((char *) (&D_80348B50)) + 0x4A))) & 0xFF) - 1`
   -> `(*((u8 *) (((char *) (&D_80348B50)) + 0x4A))) - 1`
   -> **85 -> 0** (byte-identical; resolves 17 register-only diffs in the tail block).
   Hypothesis (unconfirmed in proprietary IDO source): the redundant `& 0xFF` on an
   already-unsigned `u8` load emits no `andi`, but still consumes one temporary in IDO's
   round-robin temp allocator, rotating subsequent temp registers in the block by +1.

Live app confirmation (`compile_and_diff`, revision `d878dd78a983ffad7ffa`): **0 (byte-identical)**.

## Failed experiments that would otherwise be repeated

- Previous sessions tried holding `8` in a local `s32 n = 8; ... n - 1` (IDO folds `n - 1`
  to immediate `7`, scoring 510–1605) or keeping the unrolled loop while reordering pointer
  stores (795–1575). Neither reproduces `addiu $t2, $t1, -1` or the peeled `$t9` reuse.

## Scope

One function (`func_802CA21C` in `aero-fighters-assaul`) verified with both the isolated
and live exact judges; the sibling `func_802CA05C` in the same file used the same
`arg0->f32 = arg0->f19 - 1` read-back idiom.
