---
title: IDO 7.1 nested pointer-table dereference local and discarded-result void callee
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-17
---

## Function and symptom

N64 `aero-fighters-assaul` `func_8020321C` (146 instructions, `_aobj.c`), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 130) matched the frame, stack slots, calls, and every instruction opcode, with 26 regalloc rows starting right after `alSndpDeallocate`:

```c
s32 alSndpDeallocate(void *, s16);
...
extern s8 *gSfxAlBank;
...
    s32 temp_v;
    s32 temp_a3;
    s32 temp_s0;
    ...
    alSndpDeallocate(gSfxPlayer, gSfxSndHandles[*(u8 *)(gEmitterPool + temp_s0 + 0xAD)]);
    temp_v = *(u8 *)(gEmitterPool + temp_s0 + 0x8C);
    temp_a3 = *(s32 *)(*(s8 **)(gSfxAlBank + temp_v * 4 + 0xC) + 0x10);
```

In the target assembly, `addu $t0, $t1, $t8` puts `gSfxAlBank` (`$t1`) first and the shifted index (`$t8`) second, loads the intermediate pointer into `$v0` (`lw $v0, 0xc($t0)`), and keeps the `$t*` register rotation aligned through the rest of the function. In `best.c`, `addu $t8, $t6, $t7` put the shifted index first and shifted the `$t*` rotation for all remaining blocks.

## Source change and measured results

Exact judge (`fast_judge.py` and app `compile_and_diff`):

1. **Retype `gSfxAlBank` as a typed outer/inner struct (`ALBank` with `ALInstrument *instArray[1]` at `0xC`; `ALInstrument` with `soundArray[1]` at `0x10`), inline `temp_v` into `gSfxAlBank->instArray[...]`, and split the intermediate pointer load into a named local `ALInstrument *inst` declared in `temp_v`'s slot (`inst = gSfxAlBank->instArray[...]; snd = inst->soundArray[0];`)**:
   - **130 -> 10** (2 regalloc rows left: `lw $v1, 0xc($t0)` / `lw $a3, 0x10($v1)` vs `$v0`).
2. **Change the preceding discarded-result callee prototype `s32 alSndpDeallocate(void *, s16)` (plus `alSndpPlay`/`alSndpStop`) to `void`**:
   - **10 -> 0** (exact byte-identical match). Hypothesis (IDO's source is not public): declaring a preceding callee `s32` keeps `$v0` occupied/clobbered in IDO's coloring so the next named pointer local (`inst`) falls to `$v1` instead of `$v0`.

Implemented as Rust-only `decomp-repair` module `ido_nested_pointer_table_local` (families `ido_nested_pointer_table_local` and `ido_nested_pointer_table_local_void`, `RetroReversing/decomp-repair#3584`), which reproduces **130 -> 10** and **130 -> 0** directly from `best.c`.

## Failed experiments that would otherwise be repeated

- Retyping `gSfxAlBank` to `ALBank *` while keeping `temp_v` as a separate local: **130 -> 130** (unchanged).
- Inlining `temp_v` into `gSfxAlBank->instArray[...]->soundArray[0]` without splitting the intermediate pointer into a named local: **130 -> 177** (fixed the `addu` and preceding `$t*` registers, but allocated the intermediate pointer to `$t2` instead of `$v0` and shifted `snd`'s spill slot from `0x28($sp)` to `0x2c($sp)` because one 4-byte local was removed).
- Swapping the declaration order of `ALInstrument *inst` and `void *snd` (with `void alSndpDeallocate`): **0 -> 2** (stack spill offset shifted).
- Dropping the extra 4th argument on `fault_assert("snd", "_aobj.c", 0x43A, temp_a3)` or typing `gEmitterPool` as an `Emitter` struct array: compiled to identical instructions as the raw-offset version.

## Controlled evidence vs. single-function observation

Single-function observation on `func_8020321C` under `ido-7.1 -O2`, verified both by hand (`cand7.c` 10, `cand9.c` 0) and via the generated `decomp-repair` children (`130 -> 10` and `130 -> 0`).
