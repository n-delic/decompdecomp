---
title: IDO 7.1 big-endian by-value struct narrow param home (0x44 vs 0x47) and local void* global pointer regalloc ($v0 vs $t0)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-12
---

## Symptom and compiler

On `aero-fighters-assaul` `func_8028DBE8` (92 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score 16) differed in only 4 instructions:

1. **Stack offset (`lbu $v0, 0x44($sp)` target vs `lbu $v0, 0x47($sp)` candidate):**
   The function stores `$a1..$a3` into its caller arg-save area (`0x3C`, `0x40`, `0x44`), and then reads `lbu $v0, 0x44($sp)` (byte offset 0 of the 4-byte word home at `0x44`). Declaring `u8 arg3` puts the byte at `0x47($sp)` (big-endian low byte), while declaring `s32 arg3` turns the switch load into `lw` (score 1360).
2. **Register choice (`lui/lw/lwc1` on `$v0` target vs `$t0` candidate for `D_8032AA74`):**
   The candidate read `f32 f = *(f32 *)((s8 *)D_8032AA74 + 0x32A8);` directly from the extern pointer `D_8032AA74`, which IDO 7.1 allocated to `$t0`, and also carried dummy `s32 pad[2];` to inflate the stack frame from `0x30` to `0x38`.

## Source change and measured result

1. **By-value struct parameter** (`typedef struct { s32 a; s32 b; u8 c; } Arg1;` or `typedef struct { u8 v; } Arg3;`):
   In big-endian MIPS O32, a small struct passed by value in `$a3` (or a multi-word struct ending in `u8`) is left-justified in the register, so after `sw $a3, 0x44($sp)` its first byte is read via `lbu $v0, 0x44($sp)`. Confirmed by both callers (`func_8028CB5C`, `func_8028DA14`), which pass `arg1..arg3` as a 12-byte struct copied into `0x4($sp)..0xC($sp)` and `$a1..$a3`.
   - `fast_judge.py` score: **16 → 15** (eliminates the `0x44` vs `0x47` stack diff; only the 3 `$v0` vs `$t0` rows remain).
2. **Hoisting the extern pointer into a local `void *p = D_8032AA74;` + removing dummy `s32 pad[2];`:**
   Writing `void *p = D_8032AA74; f32 f = *(f32 *)((s8 *)p + 0x32A8);` causes IDO 7.1 to allocate the pointer in `$v0` instead of `$t0` (fixing all 3 register rows, score **15 → 10**, leaving only frame `0x40` vs `0x38`). Removing the dummy `s32 pad[2];` restores the `0x38` frame and reaches **score 0** (verified byte-identical via `compile_and_diff`, revision `8d70a7c0f3fc30111a8b`).

## Failed experiments

- `if`/`else if` chain instead of `switch`: score **1245**
- Inlining `f` directly into `func_8028D160(arg0, *(f32 *)((s8 *)D_8032AA74 + 0x32A8))`: score **410** (IDO loads `lw $a1, 0x32a8(...)` instead of `lwc1 $f0; mfc1 $a1, $f0`)
- Retyping `D_8032AA74` as `u8 *`, `f32 *`, or `struct *` without a local pointer: score **15** (still `$t0`)
- `volatile` on `D_8032AA74`: score **660**
- `ido-5.3 -O2`: same behavior (`v2` score **15**, `local_p` score **10**)

## Automation and scope

- Automated in `decomp-repair` as the Rust-only family `struct_by_value_narrow_param` (PR #3124). Verified via `decomprepair run struct_by_value_narrow_param best.c --function func_8028DBE8` + `fast_judge.py`: child 0 scores **0** directly from the saved best (16 → 0).
- Controlled evidence: each edit was measured individually and combined on `func_8028DBE8` with `fast_judge.py` and confirmed via `compile_and_diff`. The `$v0` vs `$t0` register choice for a local `void *` copy of an extern pointer is an empirical IDO 7.1 `uopt` observation (IDO source is proprietary).
