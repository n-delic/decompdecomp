---
title: IDO 7.1 NCC C++ frontend and unwrapping pointer_site_local_split blocks
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_803195E0` (renamed `findNearestActiveVehicle`), 188 instructions, N64.
- Project default compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Matched per-function profile: `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (IDO 7.1 C++ frontend `edgcpfe`).
- Saved best (score 532 under `ido-7.1`, 632 under `ido-7.1-ncc`) had `pointer_site_local_split` blocks `{ u8 *var_v0_2_site_1 = gVehicleManager; var_s3 = var_v0_2_site_1 + 0x4E3C; }` and `{ u8 *var_v0_2_site_2 = gVehicleManager; var_s3 = var_v0_2_site_2 + 0x365C; }` inside both arms of `if (var_v0 != 0)`, leaving `var_v0_2` uninitialized on that path when later `if (var_s3 == NULL)` blocks read `var_v0_2`.

The source change, and the measured result before and after (scores, the judge used):

- Measured with `fast_judge.py` and confirmed via `suggest` (`compile_and_diff`) in the running app:
  - `best.c` under `ido-7.1`: **532** (frame `-0x88` vs `-0x40`, extra `lw $v0, 0x40($sp)`, missing two `mtc1 $zero, $f22` and a `nop` before `bnez $s3`).
  - `best.c` under `ido-7.1-ncc`: **632** (frame `-0x88` vs `-0x40`, extra `lw $v0, 0x40($sp)`).
  - Unwrapping only site 1 (`pointer_site_local_unwrap` child 1) under `ido-7.1-ncc`: **102**.
  - Unwrapping only site 2 (`pointer_site_local_unwrap` child 2) under `ido-7.1-ncc`: **162**.
  - Unwrapping both `var_v0_2_site_1` and `var_v0_2_site_2` back to `var_v0_2 = gVehicleManager;` (`pointer_site_local_unwrap` child 0) under `ido-7.1-ncc`: **0 (byte-identical)** — even without collapsing any of the 18 m2c scalar locals.
- Why: under IDO 7.1 `-O2`, leaving `var_v0_2` uninitialized along the `if` path forces a live-in stack reload (`lw $v0, 0x40($sp)`) and inflates the frame from `-0x40` to `-0x88`. Separately, `ido-7.1` (`cfe`) sinks `mtc1 $zero, $f22` (`0.0f`) to the post-`if` join (`b .L13c`), whereas `ido-7.1-ncc` (`edgcpfe`) duplicates `mtc1 $zero, $f22` into both `if` arms and leaves the `nop` before `bnez $s3`, matching the retail binary byte-for-byte.
- Automated by Rust-only `decomp-repair` family `pointer_site_local_unwrap` (`RetroReversing/decomp-repair#3807`).

Failed experiments that would otherwise be repeated:

- Unwrapping `var_v0_2_site_1`/`site_2` and collapsing all duplicate `_2`/`_3` locals under `ido-7.1` (`cfe`): **620** (frame matches `-0x40` and `lw $v0, 0x40($sp)` vanishes, but `cfe` still omits the two `mtc1 $zero, $f22` in the `if` arms and the `nop` before `bnez $s3`).
- Same source under `ido-5.3`: **620** (identical diff to `ido-7.1`).
- Rewriting the `do`/`while` loops as `for` loops with `gVehicleManager` directly under `ido-7.1`: **1835** (regressed `sGameMode == 0xC` to `xori`/`sltiu` and changed register allocation).

What is controlled evidence and what is one function:

- Controlled ablation on `findNearestActiveVehicle`: switching `best.c` to `ido-7.1-ncc` alone scores 632; unwrapping `var_v0_2_site_1`/`site_2` alone under `ido-7.1` scores 620; both together score **0** (`pointer_site_local_unwrap` child 0: 632 -> 0).
- Single-function observation on `aero-fighters-assaul` `findNearestActiveVehicle`; the `pointer_site_local_unwrap` repair generalizes to any function where `pointer_site_local_split` split a pointer local that remained live after the enclosing `if`.
