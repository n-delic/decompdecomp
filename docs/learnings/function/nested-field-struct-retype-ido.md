---
title: Nested M2C_FIELD struct retype and inner-block pointer staging under IDO 7.1
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Function and mismatch

A 156-instruction N64 gameplay state function (`aero-fighters-assaul`, `func_80294BC0`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 20, 4 `regalloc` rows) had all 156 instructions right, differing only in which register held the
`0x14($s0)` inner pointer in the `else` branch: the target loaded `lw $a0, 0x14($s0)` (and `lwc1 ...($a0)`), while the
saved best loaded `lw $v0, 0x14($s0)`.

In the saved best, the outer parameter `arg0` was `void *`, accessed via two-level `M2C_FIELD` chains
(`M2C_FIELD(M2C_FIELD(arg0_copy, s8 **, 0x14), f32 *, 0x32AC)`), with a single outer temporary `s8 *temp_a0` reused
across `if`, `else if`, and `else` (plus a `do { func_802AFFA4(temp_a0, ...); } while (0);` wrapper).

## Source change and measured results

Measured with `fast_judge.py` and confirmed with `compile_and_diff` (app judge, scoring v2):

1. **Retype nested `M2C_FIELD` chains into typed `Outer`/`Inner` structs** (`Inner *unk14`, `f32 unk32AC`, `f32 mtx1[16]`,
   `f32 mtx2[16]`), inline the call-site `temp_a0` assignments, remove the `do { ... } while (0);` wrapper, and stage an
   inner-block typed pointer `Inner *p = arg0->unk14;` in `else` for the first `p->unk32AC` read while keeping
   `arg0->unk14->unk32AC` for the second read: **20 -> 5** (all 4 `$a0`/`$v0` regalloc diffs resolved; only the 8-byte
   stack frame `-0x38` vs `-0x30` remained).
2. **Keep `arg0_copy = arg0; arg1_copy = arg1;` used throughout** (as in the saved best): **5 -> 0** (byte-identical,
   156/156 instructions).

Automated as the Rust-only `decomp-repair` family `nested_field_struct_retype`
(`RetroReversing/decomp-repair#2983`), which transforms the saved best (score 20) directly to score 0 in one step.

## Failed experiments

- Removing `temp_a0` in `else` (both `0x32AC` reads as nested `M2C_FIELD`): **165**
- Using `temp_a0` for both `0x32AC` reads in `else`: **155**
- Separate `s8 *temp_else` or inner-scoped `s8 *p = M2C_FIELD(...)` without typed structs: **20** (still `$v0`)
- Typed structs without inner-block `Inner *p` staging in `else`: **170**
- Declaring `Inner *p` at the top of the function instead of inside `else`: **5** (no change from `cand_s7`, needed `arg0_copy`/`arg1_copy` for the frame)
- Unused `s32 pad` / `s32 pad[1]` / `s32 pad[2]` for the 8-byte frame: **5** (optimized out by IDO `-O2`)
- Inlining `func_80318340(...) / func_80318348(...)`: **59**

## Scope of evidence

One N64 IDO 7.1 function (`func_80294BC0`). Hypothesis (unverified in IDO source, which is proprietary): under IDO 7.1
`-O2`, reusing an outer `s8 *` temporary across unrelated branches puts the `else` live range into `$v0`, whereas typed
struct member access combined with an inner-block typed pointer local lets IDO allocate `$a0` to match the `bnel` delay
slot and both `lwc1` loads.
