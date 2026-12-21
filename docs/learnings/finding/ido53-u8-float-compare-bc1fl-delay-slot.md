---
title: IDO 5.3 vs 7.1 u8 float-compare return with bc1fl andi delay slot
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

### Symptom and compiler/flags

A 12-instruction N64 leaf predicate (`func_802FFF38` in `aero-fighters-assaul`) assigned to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` had the target sequence:

```asm
lui    $at, (0x41F00000 >> 16)
mtc1   $at, $ft0
lwc1   $ft1, 0x368($a0)
or     $v0, $zero, $zero
c.lt.s $ft0, $ft1
nop
bc1fl  .L802FFF60
andi   $t6, $v0, 0xFF
addiu  $v0, $zero, 0x1
andi   $t6, $v0, 0xFF
.L802FFF60:
jr     $ra
or     $v0, $t6, $zero
```

The defining fingerprint is `bc1fl` with `andi $t6, $v0, 0xFF` duplicated in the branch-likely delay slot and on the fall-through path, followed by `jr $ra; or $v0, $t6, $zero`.

### Source change and measured results

Under `ido-7.1`, `u8 func_802FFF38(void *arg0) { return *(f32 *)((u8 *)arg0 + 0x368) > 30.0f; }` folds the byte mask directly into `$v0` in the `jr $ra` delay slot (`bc1f; nop; addiu $v0, 1; jr $ra; andi $v0, $v0, 0xff`, score **625**).

Under `ido-5.3 -O2 -mips2`, the same direct boolean return allocates the `andi` result to `$t6` and moves `$t6` to `$v0` in the `jr $ra` delay slot, which causes `as1` to hoist `andi $t6, $v0, 0xFF` into a `bc1fl` delay slot:

- Saved best (permuter-mangled ternary under `ido-7.1`): **415** (`fast_judge.py`)
- m2c draft `s32 v = 0; if (f > 30.0f) v = 1; return v & 0xFF;` under `ido-5.3`: **770**
- `u8 v = 0; if (f > 30.0f) v = 1; return v;` under `ido-5.3`: **515**
- `u8` return with `(f > 30.0f) ? 1 : 0` under `ido-5.3`: **715**
- `u8 func_802FFF38(void *arg0) { return *(f32 *)((u8 *)arg0 + 0x368) > 30.0f; }` under `ido-5.3`: **0** (exact, applied via `compiler_experiments` + `suggest`)
- `s32 func_802FFF38(void *arg0) { return (u8)(*(f32 *)((u8 *)arg0 + 0x368) > 30.0f); }` under `ido-5.3`: **0** (exact, `fast_judge.py`)

### Failed experiments

- Under `ido-7.1`: `return (f > 30.0f) & 0xFF;`, `return (f > 30.0f) & 0xFFu;`, `u8` return with `& 0xFF`, `u8` local with `if`, and two-`return` `if` all compile to `bc1f` + `andi $v0, $v0, 0xff` in the `jr $ra` delay slot (scores **515–800**).
- Under `ido-5.3`: keeping m2c's `if` guard (`515–770`) or ternary `?: 1 : 0` (`715`) does not match; both the compiler switch (`ido-7.1` -> `ido-5.3`) and collapsing the guarded 0/1 return to a direct comparison return (`guarded_bool_return_compare` in `decomp-repair`) are required together.

### Scope of evidence

Controlled 2-compiler (`ido-7.1` vs `ido-5.3`) x 7-source comparison on one 12-instruction N64 leaf predicate (`func_802FFF38`), corroborated by the app's exact `compiler_experiments` + `suggest` verification.
