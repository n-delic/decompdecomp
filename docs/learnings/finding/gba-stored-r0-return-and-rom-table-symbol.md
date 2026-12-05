---
title: A Thumb function that leaves its stored value in r0 returns it; a ROM table read is a declared array
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

Two leaves of a GBA game, `old_agbcc -mthumb-interwork -O2`, both judged in the app.

1. A 12-instruction random-number step called from 51 places: `ldr r1, =0x03000B34; ldr r0, [r1]; lsls r2, r0, #3;
   adds r0, r0, r2; ldr r2, =0x3FFFFFDD; adds r0, r0, r2; str r0, [r1]; bx lr`. m2c drafted it `void` with
   `x * 9 + 0x3FFFFFDD`; the saved best (30) had only register rows (address in r0, value in r2).
2. A 5-instruction table lookup: `ldr r1, =0x083C5248; lsls r0, r0, #2; adds r0, r0, r1; ldr r0, [r0]; bx lr`, drafted
   as `*(s32 *)(0x083C5248 + (arg0 * 4))` (60: the `lsls` came before the pool load).

The source change, and the measured result before and after (scores, the judge used):

1. The target's last store is `str r0` and nothing writes r0 after it: the function returns the value it stores.
   `s32 f(void)` with `return temp;` after the store: 30 -> 10. Then `x * 9` as `x + (x << 3)` (the value first, so the
   sum ties to the value's register, which dies there): 10 -> 0. `(x << 3) + x` stays at 10. Matched C:
   `s32 *p = (s32 *)0x03000B34; s32 x = *p; return *p = x + (x << 3) + 0x3FFFFFDD;`.
   decomp-repair `arm_stored_return_value` then `shift_add_base_first`.
2. `extern s32 D_083C5248[]; return D_083C5248[arg0];`: 60 -> 0. With an integer address gcc folds the constant into the
   sum after the shift; a symbol is an address operand of its own and is loaded first. decomp-repair
   `constant_address_table_symbol`.

Failed experiments that would otherwise be repeated:

- (1) void with any spelling of the product (`* 9`, `(x << 3) + x`, `x + (x << 3)`, through a pointer local, as an
  `extern` global, `u32`): 30-35. Returning with `* 9`: 35 (a pointer local) or 10 (the saved temp). Reusing `x` for
  the result (`x = x + (x << 3) + K; *p = x; return x;`): 525.
- (2) a pointer local, `((s32 *)ADDR)[i]`, a `u32` index, `*((s32 *)ADDR + i)`: all 60.

What is controlled evidence and what is one function:

One function each. Neither family's first step was offered by the library before (`stored_return_value` reads MIPS
`$v0` only; `multiply_shift_add` takes a plain local and writes the shift first; `ram_address_symbol_inline` names
scalar work-RAM words only).
