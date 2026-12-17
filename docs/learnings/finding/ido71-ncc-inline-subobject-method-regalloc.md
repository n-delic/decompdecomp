---
title: IDO 7.1 NCC C++ inline subobject setter and getter methods allocate $a1 instead of $v1 for subobject base addiu
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-17
---

### Symptom and compiler

`func_803040B0` in `aero-fighters-assaul` (N64, 59 instructions, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

Two distinct mismatches blocked matching:

1. **Float-argument register swap (score 50, 10 regalloc rows):**
   - Target loads `$a1` into `$f14` (`arg1`) and `$a2` into `$f12` (`arg2`), passes `$f12` (`arg2`) to both `func_803039A0` and `func_80303A74`, and passes `$f14` (`arg1`) via `mov.s $f12, $f14` to 1-arg `func_803096C0`.
   - The saved `best.c` passed `arg1` to `func_803039A0(arg0, arg1)` (matching `mfc1 $a1, $f12` only by coincidence because `arg1` was in `$f12`) and passed two arguments `func_803096C0(arg1, arg1)` (which forced `mov.s $f14, $f12` instead of `mov.s $f12, $f14`).
2. **Subobject pointer register `$a1` vs `$v1` (score 10, 2 regalloc rows):**
   - Target emits `lwc1 $f0, 0x32ac($v0); addiu $a1, $v0, 0x6d0; sub.s $f4, $f0, $f14; swc1 $f4, 0x170($a1)` without folding `0x6d0 + 0x170` into `0x840($v0)`.
   - Under C `ido-7.1 -O2`, staging `base = *(u8 **)(arg0 + 0x14) + 0x6D0;` and `temp = *(f32 *)(*(u8 **)(arg0 + 0x14) + 0x32AC);` prevented folding to `0x840($v0)` and kept `lwc1 $f0`, but `uopt` consistently assigned `base` to `$v1` (`addiu $v1, $v0, 0x6d0; swc1 $f4, 0x170($v1)`) instead of `$a1`.

### Source change and measured result

All local scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) in the live app via `suggest` (`get_function(section="summary")` = `matched; 59 instructions; saved historical score 0`):

1. **Fix `func_803039A0(arg0, arg2)` and drop the spurious 2nd argument on `func_803096C0(arg1)` under `ido-7.1 -O2`** (`50 -> 10`):
   - Eliminated all 8 float-register diffs (`$f14`/`$f12` swap) because `arg2` is now used in both outer branches (`temp_v0 == 2` and `temp_v0 == 1`) while `arg1` is only used inside the nested `temp_v0 == 0` branch.
   - Left only the 2 rows `addiu $a1, $v0, 0x6d0` / `swc1 $f4, 0x170($a1)` vs `$v1` (verified via `compile_and_diff`, score **10**).
2. **Switch to `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` (`edgcpfe` C++) and express the subobject write and inner load as C++ struct inline methods** (`10 -> 5 -> 0`):
   ```cpp
   struct Sub {
     u8 pad[0x170];
     f32 unk170;
     inline void set(f32 v) { unk170 = v; }
   };
   struct Inner {
     u8 pad0[0x6D0];
     Sub sub;
     u8 pad1[0x32AC - 0x6D0 - sizeof(Sub)];
     f32 unk32AC;
     inline f32 get() { return unk32AC; }
   };
   // ...
   arg0->inner->sub.set(arg0->inner->get() - arg1);
   ```
   - With `1 == temp_v0` (clean): score **5** (all 58 other instructions exact, including `lwc1 $f0, 0x32ac($v0)`, `addiu $a1, $v0, 0x6d0`, and `swc1 $f4, 0x170($a1)`; only `bne $v0, $v1` vs `bne $v1, $v0` remained).
   - Keeping `(temp_v0 ^ 0) == 1` (from the saved best's scaffolding for `bne $v1, $v0`): score **0 (byte-identical)**.

Hypothesis (not confirmed in compiler source): under `ido-7.1-ncc` (`edgcpfe`), inlining member methods `Sub::set` (taking implicit `this = &arg0->inner->sub`, i.e., `inner + 0x6D0`) and `Inner::get()` creates separate `this`/return webs that prevent folding `0x6D0 + 0x170`, preserve `$f0` for the loaded `unk32AC`, and color the subobject `this` pointer into `$a1` instead of `$v1`.

### Failed experiments

Under `ido-7.1 -O2` (all **10** or worse):
- Dropping only the extra arg on `func_803096C0(arg1)` without fixing `func_803039A0(arg0, arg2)`: **145** (`mov.s $f12, $f14` missing because `arg1` stayed in `$f12`).
- Reordering `base` and `temp`, declaring `base` inside the `if` block, `void *`/`f32 *`/`s32`/`Sub *` casts, `register u8 *base`, `do { base = ...; } while (0)`, `s32 ret = 1`, `volatile f32 *`, `(0, ...)` with `temp`, and `prove_chain.py --families all` (340 children): all **10** (identical `$v1`).
- `base = *(arg0 + 0x14); temp = *(base + 0x32AC); base += 0x6D0;`: **10** (moves `addiu` to `$v0` instead of `$v1`, still not `$a1`).
- `u8 *p = *(arg0 + 0x14); base = p + 0x6D0; ...` or inline `arg0->inner->sub.unk170 = ...`: **250–295** (IDO folds `0x6D0 + 0x170` to `0x840($v0)`).
- Other C profiles (`ido-7.1 -O3`, `ido-7.1 -O2 -g3` = 2170, `ido-5.3 -O2`, plain C on `ido-7.1-ncc -O2`): **10** (unchanged).

Under `ido-7.1-ncc -O2`:
- Free `static inline void set_sub(u8 *sub, f32 v)` (with or without `static inline f32 get_val(u8 *in)` or `f32 temp`): **255–295** (`edgcpfe` still folds `0x6D0 + 0x170` to `0x840($v0)`).
- C++ `Sub::set(arg0->inner->unk32AC - arg1)` without `Inner::get()`: **55** (missing `$f0` return web shifts float temps to `$f4/$f6/$f8`).

### Scope of evidence

Single function (`func_803040B0` in `aero-fighters-assaul`) with controlled ablations across both `ido-7.1` and `ido-7.1-ncc`. Note that the final byte-identical match relies on `(temp_v0 ^ 0) == 1` scaffolding for the `bne $v1, $v0` operand order (clean `1 == temp_v0` scores 5).
