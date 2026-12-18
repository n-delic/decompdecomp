---
title: IDO 7.1 repeated inline vtable pointer load reserves extra spill slot below CSE spill
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
families: [ido_vtable_ptr_local_extract]
---

## Case

`func_802B3EE4` (289 instructions, N64) in `aero-fighters-assaul`, compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

Starting from the saved best (score 289, which used `f32 sp34[4]` plus 6 `__repair_unused_frame_*` fillers, a stray 3rd argument on `func_8021ACB0`, sorted `switch` order instead of the target's `0x88, 0x68, 0x69, 0x86, 0x87, 0x54` dispatch, and an explicit `void *sp20;` local):
- Dropping the stray 3rd argument on `func_8021ACB0`, promoting `f32 sp34[16]` while removing the 6 filler locals and `temp`/`var_a2`/`temp_v0`/`temp_v1`/`sp20`, and matching the target's 6-branch dispatch order with `if (arg1 == ...) goto` dropped the score from **289 -> 17** (`cand4b.c`).
- At score 17, all 289 instructions, registers, and frame size (`0x78`) matched (`sp74` at `0x74`, `sp34[16]` at `0x34..0x73`, `sp30` at `0x30`, `sp2C` at `0x2c`, `$ra` at `0x1c`, `$s0` at `0x18`, `arg1` at `0x7c`), and only 17 stack-offset rows differed: IDO CSE-spilled `arg0 + 0x1A4`, `arg0 + 0x364`, and `arg0 + 0x4F8` to `0x24($sp)` instead of `0x20($sp)`.

## Mechanism (hypothesis)

Hypothesis (unconfirmed in proprietary IDO source): in `cand4b.c`, the three virtual calls on `arg0 + 0x27C` loaded the vtable pointer twice inline inside each call expression:
```c
M2C_FIELD(*(void **)(arg0 + 0x27C), void (**)(void *), 0x1C)(
    *(s16 *)(*(u8 **)(arg0 + 0x27C) + 0x18) + arg0 + 0x1A4);
```
while `arg0 + 0x1A4` was live across those calls into `func_802D5074(arg0 + 0x1A4, 1)`. That caused IDO 7.1 `uopt` to reserve 8 bytes (`0x24` used for the CSE spill, `0x20` unused) below the 4-byte `func_803096D8(...)` nested-call temporary (`0x28`), so any added 4-byte local grew the frame to `0x80`.

Controlled diagnostics confirmed:
- Replacing the `0x27C` vcalls with a direct call `func_8021BA90()` (keeping `arg0 + 0x1A4` spilled across it and adding one 4-byte local) kept the frame at `0x78` and placed the CSE spill at `0x20($sp)`.
- Un-nesting `func_803096D8` (`sp74 = func_803096D8(...); func_80318E00(arg0, sp74);`) shifted the CSE spill up by 4 bytes (`0x24($sp)` -> `0x28($sp)`), confirming `0x28($sp)` was the nested-call temp.

## Source change and measured result

Extracting the repeated inline vtable pointer loads into a local `u8 *vt;` assigned before each `0x27C` virtual call:
```c
u8 *vt;
...
vt = *(u8 **)(arg0 + 0x27C);
M2C_FIELD(vt, void (**)(void *), 0x1C)(*(s16 *)(vt + 0x18) + arg0 + 0x1A4);
```
eliminated the extra 4-byte spill reservation, placed `vt`'s local home at `0x28($sp)` and the `func_803096D8` temp at `0x24($sp)`, and shifted the CSE spill of `arg0 + 0x1A4` / `0x364` / `0x4F8` to `0x20($sp)` inside the `0x78` frame:

- `cand4b.c` -> `vt_27C` (or `vt_all`): **17 -> 0** (byte-identical, verified with `fast_judge.py` and live `compile_and_diff`, zero scaffolding).
- Added Rust-only repair family `ido_vtable_ptr_local_extract` / `ido_vtable_ptr_local_extract_all` in `RetroReversing/decomp-repair#3654` (`src/modules/ido_vtable_ptr_local_extract.rs`); verified `decomprepair propose cand4b.c --function func_802B3EE4 --only ido_vtable_ptr_local_extract --json` emits child 1 (`0x27C`) and child 2 (`0x1A0` + `0x27C`) both scoring **0** in `fast_judge.py`.

## Failed experiments

- Adding `s32 pad;` / `u8 d;` / `void *sp20;` to `cand4b.c` without extracting `vt`: grew frame `0x78 -> 0x80` (score **52**).
- Reassociating `*(s16 *)(...) + arg0 + 0x1A4` or using `M2C_VTableEntry` (`(*(M2C_VTableEntry **)((s8 *)arg0 + 0x27C))[k].fn(...)`): still **17** (or **52** with `s32 pad;`), because the vtable pointer was still loaded twice inline.
- Struct-retyping `arg0`, changing `sp34` to `f32[4][4]` or `struct { f32 m[16]; }`, changing `void` return prototypes, or compiling with `ido-5.3 -O2 -mips2`: all **17** (`0x24($sp)`).

## Scope

One N64 IDO 7.1 function (`func_802B3EE4`, `aero-fighters-assaul`) with controlled single-variable ablations (direct call vs inline vcall, nested vs split `func_803096D8`, `vt` local extraction), reproduced automatically by `ido_vtable_ptr_local_extract` (`RetroReversing/decomp-repair#3654`).
