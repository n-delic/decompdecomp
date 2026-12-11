---
title: IDO 7.1 loop load-temp first-use polarity controls counter register ($v1 vs $a2)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [load_temp_first_use_inline]
date: 2026-12-11
---

## Function and compiler

A 55-instruction N64 object-lookup/spawn function compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: a loop walks a 4-element pointer array at `arg0 + 0x67AC` up to `*(u8 *)(arg0 + 0x67BC)`, returning `NULL` if an entry is non-NULL with `*(u8 *)(entry + 4) == 1 && *(s32 *)entry == arg1`, then calls an allocator and virtual-method initializer on the newly allocated object.

Target loop register assignment: `$v0` = loaded entry pointer, `$v1` = unused, `$a0` = advancing pointer `p`, `$a1` = hoisted constant `1`, `$a2` = loop counter `i`, `$a3` = count `n`.

## Source change and measured results

Measured with the standalone app judge (`fast_judge.py`) and confirmed byte-identical in the running app (`compile_and_diff`):

- Baseline saved best (score **15**, 3 regalloc rows: `i` in `$v1` instead of `$a2`): staged the load through the outer return local `r = *(void **)(p + 0x67AC); temp = (void *)r;` and used `(temp, expr, expr)` in the `if` guard (`temp=$v0, i=$v1, n=$a3`, `$a2` unused).
- Plain `temp = *(void **)(p + 0x67AC);` with `(temp, temp, temp)` in the `if` guard: score **25** (`temp=$v0, i=$v1, n=$a2`, `$a3` unused).
- Plain `temp = *(void **)(p + 0x67AC);` with `(temp, expr, expr)`: score **20** (`temp=$v1, i=$a2, n=$a3`, `$v0` unused).
- **Match (score 0)**: collapsed `r = expr; temp = (void *)r;` to `temp = *(void **)(p + 0x67AC);` and flipped the `if` guard to `(expr, temp, temp)`:
  ```c
  temp = *(void **)(p + 0x67AC);
  i += 1;
  if ((*(void **)(p + 0x67AC)) != NULL && *(u8 *)((s8 *)temp + 4) == 1 && *(s32 *)temp == arg1) {
      return NULL;
  }
  ```
  Hypothesis (unconfirmed in IDO source, which is proprietary): placing the raw memory expression at the first check and `temp` at the two dereferences lets the expression take `$v0` while `temp` claims/coalesces the `$v1` slot, pushing `i` into `$a2` and `n` into `$a3` with `$v1` unused in the emitted code.

## Failed experiments

- Clean typed-struct `for (i = 0; i < arg0->count; i++)` (under both `ido-7.1` and `ido-7.1-ncc`): score **125** — already puts `items[i]` in `$v0`, `i` in `$a2`, and `n` in `$a3`, but IDO emits an extra `move $v1, $a0` for the strength-reduced pointer instead of reusing `$a0`, and puts `1` in `$a0` instead of `$a1`.
- Caching `n` in an `s32` or `u8` local before a `for` loop: score **6641–6746** (IDO 4-way unrolls the loop).
- `ido-7.1-ncc` on the saved best (with `extern "C"` wrapper): score **20** (same 3 `$v1`/`$a2` diffs plus `addu $a0, $a2, $t0` operand swap on the vtable `this`-adjustment).
- `ido-7.1 -O3` (**1275**) and `ido-5.3 -O2` (**125** on struct `for`).
- `prove_chain.py --families all` on the saved best: 0 of 339 children improved on 15.

## Controlled evidence vs single function

- Single-function observation on one 55-instruction IDO 7.1 function, with an automated sweep over all 8 `{temp, expr}` combinations in the 3 `if` slots showing `(expr, temp, temp)` is the unique score-0 combination (`ttt=25, tte=20, tet=20, tee=20, ett=0, ete=25, eet=25, eee=25`).
- Automated in `decomp-repair` as the Rust-only family `load_temp_first_use_inline` (`RetroReversing/decomp-repair#2954`); verified that `decomprepair propose --only load_temp_first_use_inline` on the saved best emits the score-0 child as child 0.
