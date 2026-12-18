---
title: IDO 7.1 stack-home budget and vtable local vs object pointer (v0/v1)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Function and compiler

- **Function:** `func_802D6698` (133 instructions, N64, Aero Fighters Assault)
- **Compiler / flags:** `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`
- **Symptom:** Saved best (score 302) had `sp6C` at `0x90($sp)` instead of `0x6C($sp)`, two extra dead stores to `sp40[1]`/`sp40[0]` before `func_802CF280` (pushing the real spills of `temp_fa0_2`/`var_fa1` to `0x88($sp)` and `0x70($sp)` instead of `0x44($sp)` and `0x40($sp)`), and a `$v0`/`$v1` register swap on the indirect cfront virtual call through `*(arg0 + 0xDC)->0x1A0`.

## Source change and measured results

Measured with the app's `fast_judge.py` and confirmed with `compile_and_diff` (`setup.py try`):

1. **Remove 9 dead outer m2c temporaries + size `sp6C[18]` + drop dead `sp40[0..1]` stores + resize `sp40[6]` -> `sp48[4]` + inline `sp3C` (`arg0 + 0x2C`):**
   - IDO 7.1 `-O2` reserves a 4-byte stack home for every declared scalar local even when it stays in a register. The 9 outer m2c temporaries (`temp_fa0`, `temp_fa0_2`, `temp_fa1`, `var_ft5`, `temp_fv0`, `temp_fv1`, `temp_fv1_2`, `var_fa1`, `temp_v0`) occupied `0x6C..0x8F` (36 bytes), pushing `sp6C` up from `0x6C` to `0x90` and forcing `temp_fa0_2`/`var_fa1` to spill to `0x88`/`0x70`.
   - Removing those outer temporaries, declaring `M2C_UNK sp6C[18]` (`0x48` bytes for `0x6C..0xB3`), placing `sp68`, `sp64`, `sp60`, two 4-byte locals (`0x5C`/`0x58`), `f32 sp48[4]` (`0x48..0x54`), `temp_fa0_2` (`0x44`), and `var_fa1` (`0x40`) inside the `if` block, and inlining `sp3C` (`arg0 + 0x2C`, CSE-spilled to `0x3C`) eliminated every stack, extra, and reorder diff: **score 302 -> 25** (only 5 regalloc rows left).
2. **Keep only the vtable pointer in a local (`void *vt`), inline the member-object pointer (`M2C_FIELD(arg0, u8 **, 0xDC)`), and drop `temp_fv0` so the local count stays constant:**
   - With both `obj` and `vt` as locals (or both inlined), IDO 7.1 allocated `obj` to `$v0` and `vt` to `$v1`. Keeping only `vt` as a local flipped them (`obj` -> `$v1`, `vt` -> `$v0`), dropping **score 25 -> 5** (only `addu $a0, $v1, $t2` vs `addu $a0, $t2, $v1` left).
3. **Order the `this` adjustment as `ptr + off` (`M2C_FIELD(arg0, u8 **, 0xDC) + M2C_FIELD(vt, s16 *, 0x60)`):**
   - Flipped `addu $a0, $v1, $t2` -> `addu $a0, $t2, $v1`: **score 5 -> 0** (exact byte-identical match, 133/133 instructions).

Generalized as Rust-only `decomp-repair` family `ido_vtable_inline_obj_local_vt` (PR RetroReversing/decomp-repair#3653).

## Failed experiments

- Replacing `sp40[6]` with four plain `f32` scalars (`sp54`, `sp50`, `sp4C`, `sp48`) let `sp54` steal `$f18` from `var_ft5` and spilled `sp60` instead (score 3084 / 3225).
- Keeping `sp40[1] = temp_fa0_2; sp40[0] = var_fa1;` and reading them back after `func_802CF280` broke the `bc1fl` / `jal` delay-slot spills (score 598).
- Declaring `register void *vt;` or `register u8 *obj;` grew or shifted the frame (score 41 / 61) without swapping `$v0`/`$v1`.
- Writing `(void *)((s32)M2C_FIELD(vt, s16 *, 0x60) + (s32)M2C_FIELD(arg0, u8 **, 0xDC))` or `off + ptr` produced `addu $a0, $v1, $t2` (score 5); `ptr + off` produced `addu $a0, $t2, $v1` (score 0).

## Scope of evidence

One function (`func_802D6698`), verified end-to-end with the exact IDO 7.1 judge (`score 0`). The register-priority explanation (`vt` local getting `$v0` over inlined `obj` in `$v1`) is a hypothesis from the measured compile, not traced in IDO's compiler source.
