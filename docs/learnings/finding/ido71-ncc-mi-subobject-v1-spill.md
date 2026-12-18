---
title: IDO 7.1 NCC C++ multiple-inheritance subobject inline method spills adjusted this in $v1 (not volatile $t7/$t0)
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
---

### Symptom and compiler

`func_80287824` in `aero-fighters-assaul` (N64, 89 instructions, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

Two distinct mismatches blocked matching from the saved best (score 165):

1. **Swapped zero-argument float vs integer prototypes (score 165 -> 45):**
   - Target passes `0.0f` to the virtual call at `vtable + 0x1C` (`addiu $a1, $zero, 0`) and integer `0` to `func_80287D64` (`move $a1, $zero`, matching `func_80287D64`'s matched `u8` parameter).
   - The saved `best.c` had them swapped (`UnkFunc1C` declared with `s32` taking `0`; `func_80287D64` declared with `f32` taking `0.0f`), producing two `addiu`/`move` diffs.
2. **Subobject pointer spill in `$v1` vs `volatile` `$t7`/`$t0` (score 45 -> 0):**
   - Between two virtual calls on the subobject at `arg0 + 0x6C` (vptr at `arg0 + 0x11C`, `this`-adjustments `vtable[0x20]`/`vtable[0x18]`), the target computes `addiu $v1, $s0, 0x6c; sw $v1, 0x28($sp)`, calls `copy_matrix(arg0 + 0x70, arg1)`, reloads `lw $v1, 0x28($sp)`, and writes `addiu $t7, $zero, 1; sb $t7, 0xac($v1)`.
   - Under C `ido-7.1 -O2`, any non-volatile spelling of `arg0 + 0x6C` folded `(arg0 + 0x6C) + 0xAC` into `sb $t7, 0x118($s0)` (dropping the spill and shrinking the frame `0x38 -> 0x28`, score 826). Forcing the `0x28($sp)` spill with `s8 *volatile temp_v1;` (or `&temp_v1` / 1-element array) kept the exact instructions and `0x38` frame, but `ugen` allocated `$t7` on store and `$t0` on load instead of UOPT's `$v1`, cascading into 9 register-allocation diffs (`$t7/$t0/$t8/$t1/$t2` vs `$v1/$v1/$t7/$t8/$t1`).

### Source change and measured result

All local scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) in the live app via `suggest` (`get_function(section="summary")` = `matched; 89 instructions; saved historical score 0`):

1. **Fix `UnkFunc1C(s8 *, f32)` passing `0.0f` and `func_80287D64(s8 *, u8)` passing `0` under `ido-7.1 -O2`** (`165 -> 45`, submitted via `compile_and_diff`):
   - Eliminated both `addiu $a1, $zero, 0` / `move $a1, $zero` diffs, leaving only the 9 register diffs cascading from `temp_v1`.
2. **Switch to `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` (`edgcpfe` C++) and model `arg0` as a multiple-inheritance class whose second base `SubObj` sits at offset `0x6C` with virtual methods `v2`/`v3` and inline `set_mtx`** (`45 -> 18 -> 16 -> 6 -> 0`):
   ```cpp
   struct SubData {
       s8 pad0[4];
       s8 mtx[0xA8];
       s8 dirty;
       s8 pad_b[3];
   };
   struct SubObj : public SubData {
       virtual void v0();
       virtual void v1();
       virtual void v2(f32);
       virtual void v3(s32, f32);
       inline void set_mtx(s32 arg1) {
           copy_matrix(mtx, arg1);
           dirty = 1;
       }
   };
   struct Base6C { s8 pad0[0x6C]; };
   struct OuterInh : public Base6C, public SubObj {};
   ```
   - Calling `((OuterInh *)arg0)->v3(3, *(f32 *)(arg0 + 0x60))`, `((OuterInh *)arg0)->set_mtx(arg1)`, and `((OuterInh *)arg0)->v2(0.0f)` immediately produced exact `addiu $v1, $s0, 0x6c; sw $v1; ...; lw $v1; addiu $t7, $zero, 1; sb $t7, 0xac($v1)` and exact `addu $a0, $t6/$t8, $s0` (`45 -> 18`, frame `0x48` vs `0x38` plus `$t0` vs `$t1` on `0xF6`).
   - Dropping unused `temp_v0` (`18 -> 16`, frame `0x40`).
   - Moving `*(s16 *)(arg0 + 0xF6) = 1;` after the four `0xE2..0xE8` stores (`16 -> 6`, zero register diffs, `sw $v1` at `0x28($sp)`, only `0x40` vs `0x38` frame left).
   - Dropping `var_fv1` and `var_fone` locals by storing `1.0f` directly before `func_80287E54` and reusing dead `arg2 = 1.0f;` afterwards (`6 -> 0`, byte-identical).

Hypothesis (not confirmed in compiler source): under `ido-7.1-ncc` (`edgcpfe`), when a multiple-inheritance derived pointer (`OuterInh *`) is implicitly adjusted to a secondary base (`SubObj *`, `+0x6C`) for both an inline method (`set_mtx`) containing a call (`copy_matrix`) and a following virtual call (`v2`), `edgcpfe` materializes the adjusted base `this` in a non-volatile UOPT temporary that UOPT colors to `$v1` and caller-save spills to `0x28($sp)`. Using a member subobject (`struct Outer { s8 pad[0x6C]; SubObj sub; }`) or replacing either `set_mtx` or `v2` with manual C code loses the `$v1` spill (score `816–826`).

### Failed experiments

Under `ido-7.1 -O2` (all **45** or worse after fixing `0`/`0.0f`):
- Non-volatile `temp_v1` (plain, struct pointer, union, 4-byte struct box, comma operator `(0, arg0 + 0x6C)`, `s32` cast, `do { } while (0)`, LHS-before-RHS-call comma `((SubObj *)(arg0 + 0x6C))->dirty = (copy_matrix(...), 1)`, inlined `(arg0 + 0x6C)` at all 4 sites): all folded `0x6C + 0xAC` into `0x118($s0)` (**826**).
- Stack-home spills (`s8 *volatile temp_v1`, `SubObj *volatile`, `volatile u32`, `s8 *temp_v1[1]`, dead `&temp_v1`, `register s8 *volatile`, block-scoped `volatile`): all **45** (`$t7`/`$t0` instead of `$v1`).
- Other profiles (`ido-5.3 -O2`: **45**; `ido-7.1 -O3`: **45**; `ido-7.1 -O2 -g3`: **680**; `-O2 -mips1`: **2775**; `-O1`: **12547**).

Under `ido-7.1-ncc -O2`:
- Member subobject (`struct Outer { s8 pad0[0x6C]; SubObj sub; }` with `sub.set_mtx`, `get_sub()->set_mtx`, `ref_sub().set_mtx`, `sub.set_dirty((copy_matrix(...), 1))`): all **826** (folded to `0x118($s0)`).
- Multiple-inheritance `OuterInh` with `v2` manual or `set_mtx` expanded inline: **816** (loses the `$v1` spill).
- `OuterInh` with `set_mtx(s32 &arg1)` or `const s32 &arg1`: **1048**.

### Scope of evidence

Single function (`func_80287824` in `aero-fighters-assaul`) with controlled ablations across `ido-7.1`, `ido-5.3`, and `ido-7.1-ncc`. Note that the final byte-identical match reuses the dead parameter `arg2 = 1.0f;` after `func_80287E54(arg2, arg3)` to avoid reserving a 4-byte local home for `var_fone` (keeping `f32 var_fone` scores 6 with frame `0x40` vs `0x38`).
