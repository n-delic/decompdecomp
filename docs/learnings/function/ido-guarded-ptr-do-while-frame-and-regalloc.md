---
title: IDO 7.1 guarded pointer-cached do-while inflates frame and shifts reload register
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-16
families: [guarded_ptr_do_while_to_while]
---

## What the function looked like and the exact compiler and flags

- Function: `func_802F926C` in `aero-fighters-assaul` (N64, 129 instructions)
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`
- Saved best (score 19): had 9 stack-offset mismatches (`-0x58` frame instead of `-0x50`, `sp34` at `0x30($sp)` instead of `0x34($sp)`, `arg1` spill at `0x5c($sp)` instead of `0x54($sp)`) and 2 register-allocation mismatches inside the `do-while` loop (`addu $a0, $v0, $t4; lwc1 $f8, ($a0)` instead of `$t5`).
- The saved best had:
  1. An unused scalar local `s32 sp3C;`
  2. A pointer-cached guarded `do-while` loop:
     ```c
     a2 = (f32 *) (r->field_54 + (r->field_8 * 0x24));
     if ((*a2) <= fs0)
     {
       do
       {
         if (func_802F8CD0(arg0, a2 + 1) == 0) { r->field_A = 0; return; }
         fs0 -= *((0, (f32 *) (r->field_54 + (r->field_8 * 0x24))));
         r->field_8 = r->field_8 + 1;
         (*r).field_0 = fs1;
         a2 = (f32 *) (r->field_54 + ((r->field_8 & 0xFFFF) * 0x24));
       }
       while ((*a2) <= fs0);
     }
     ```
  3. `s32 unused_pad;` declared one line below `f32 fs0;`, placing its spill at `0x3c($sp)` once the frame shrank to `-0x50`.

## The source change and measured result before and after

Judged with `fast_judge.py` and confirmed via `compile_and_diff` (`setup.py try`, rev `fcad861ec541545d06a9`):

1. Saved best baseline: **score 19** (9 stack, 2 regalloc).
2. Drop unused `s32 sp3C;`: **19 -> 14** (fixes all five `0x34($sp)` offsets; leaves `-0x58` vs `-0x50` frame and 2 regalloc diffs).
3. Rewrite the pointer-cached guarded `do-while` back into a natural `while` loop (`while (*((f32 *)(r->field_54 + (r->field_8 * 0x24))) <= fs0)` or typed `while (r->field_54[r->field_8].f0 <= fs0)`), drop `f32 *a2;`, substitute `a2 + 1` in the body, and strip the `(0, ...)` comma wrapper: **14 -> 6** (restores `-0x50` frame and eliminates both `$a0` vs `$t5` regalloc diffs; leaves only `unused_pad` at `0x3c($sp)` instead of `0x40($sp)`).
4. Move `s32 unused_pad;` one declaration above `f32 fs0;`: **6 -> 0** (exact byte-identical match).

Implemented as the Rust-only `decomp-repair` family `guarded_ptr_do_while_to_while` (`RetroReversing/decomp-repair#3482`), which scans leading declarations past initialized declarations (such as `Rec *r = (Rec *) arg0;`), rewrites the guarded pointer `do-while` to `while`, drops the dead pointer and unreferenced locals, and emits adjacent declaration swaps among the remaining simple locals. On `func_802F926C`'s saved best (score 19), it generates 6 variants: variant 0 scores **6** and variant 3 scores **0**.

## Failed experiments that would otherwise be repeated

- Removing `unused_pad` (reading `D_8032AA74` directly): **3096** (target loads `D_8032AA74` once into `0x40($sp)` and reuses it).
- Changing parameter `void *arg0` to `Rec *r` and inlining `sp34` while keeping the `a2` guarded `do-while`: **10** (fixes all stack offsets, but cannot fix the `$a0` vs `$t5` regalloc diff inside the `do-while`).
- Stripping `(0, ...)` alone without converting the `do-while` to `while`: **51** (regresses).
- Replacing the reload with `*a2`: **3319** (regresses).

## What is controlled evidence and what is one function

- Single-function observation on `func_802F926C` under `ido-7.1 -O2`.
- Hypothesis (unconfirmed in IDO source, which is proprietary): under IDO 7.1 `-O2`, every declared top-level scalar/pointer local reserves a 4-byte stack home slot in declaration order even when kept in registers; additionally, keeping `a2` alive across the `do-while` changes temporary register availability inside the loop (`$a0` vs `$t5`), and existing declaration-reordering families (`declaration_front`, `scalar_slot_swap`) did not fire because `declaration_block` stops at an initialized leading declaration (`Rec *r = (Rec *) arg0;`).
