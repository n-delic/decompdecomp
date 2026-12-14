---
title: IDO 7.1 constructor ||-alloc parameter copy prevents sw $ra in bnez delay slot
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
family: or_alloc_param_collapse
---

## What the function looked like

`func_8029206C` in `aero-fighters-assaul` (N64, 37 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) is a C++ constructor with an optional `this` allocation:

```c
void *func_8029206C(void *arg0) {
    void *temp_v0;
    u8 *var_s0;

    var_s0 = arg0;
    if ((arg0 != NULL) || (temp_v0 = SystemHeap_Malloc(0xE24), var_s0 = temp_v0, (temp_v0 != NULL))) {
        func_803172C4(var_s0);
        M2C_FIELD(var_s0, M2C_UNK **, 0x1A0) = &D_8033F140;
        func_802D3CB0(var_s0 + 0x1A4);
        ...
    }
    return var_s0;
}
```

The target prologue places `sw $ra, 0x1c($sp)` in the delay slot of `bnez $a0`:

```asm
addiu $sp, $sp, -0x20
sw    $s0, 0x18($sp)
move  $s0, $a0
bnez  $a0, .L80292090
 sw   $ra, 0x1c($sp)
```

With m2c's separate `var_s0 = arg0;` copy and comma-assigned `temp_v0`, IDO 7.1 emits `sw $ra, 0x1c($sp)` before `bnez $a0` (with `move $s0, $a0` in the delay slot), scoring 120 (4 reordered rows).

## Source change and measured result

Collapse `var_s0` and `temp_v0` directly onto `arg0`, casting `((u8 *)arg0)` where pointer arithmetic is used on `void *arg0`:

```c
void *func_8029206C(void *arg0) {
    if ((arg0 != NULL) || ((arg0 = SystemHeap_Malloc(0xE24)) != NULL)) {
        func_803172C4(arg0);
        M2C_FIELD(arg0, M2C_UNK **, 0x1A0) = &D_8033F140;
        func_802D3CB0(((u8 *)arg0) + 0x1A4);
        ...
    }
    return arg0;
}
```

- Before (saved m2c `best.c`): score 120 (`fast_judge.py` and app `compile_and_diff`).
- After (direct collapse and `decomp-repair` family `or_alloc_param_collapse` PR #3360): score 0 (byte-identical).

## Failed experiments not worth repeating

- Rewriting as early-return `if (arg0 == NULL) { var_s0 = Malloc(...); if (!var_s0) return var_s0; }`: scored 880 (branch structure changes).
- Keeping `var_s0` while removing `temp_v0` (`if ((var_s0 != NULL) || ((var_s0 = Malloc(...)) != NULL))`): scored 460–560.
- `&&`-comma forms or adding extra `arg0 = var_s0` copies: stayed at 120.

## Scope of evidence

One function measured directly (`func_8029206C`, 120 -> 0); the same `if ((arg0 != NULL) || ((arg0 = SystemHeap_Malloc(...)) != NULL))` pattern also matches matched neighbours `func_802A0A20`, `func_8028883C`, `func_803056B8`, `func_802D9764`, `func_80322698`, and `func_802BD20C`. Compiler explanation is a hypothesis (unconfirmed in proprietary IDO source).
