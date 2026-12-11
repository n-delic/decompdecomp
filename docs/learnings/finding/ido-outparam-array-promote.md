---
title: IDO out-param scalar buffer promoted to array with filler and local cleanup
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## What the function looked like

`func_803169EC` in Aero Fighters Assault (71 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The function allocates a 64-byte (`0x40`) local struct/matrix buffer at `0x30($sp)` and passes its
address (`&sp30`) to two callees (a virtual method call and `func_80302558`) without indexing it
locally. Because `sp30` is never indexed inside the function, m2c emitted it as a 4-byte scalar
(`M2C_UNK sp30;`). Earlier search passes padded the missing frame size with seven
`s32 __repair_unused_frame_1..7;` locals, leaving the saved best stuck at score 5 for 71+ hours:
target had `sp74` at `0x74($sp)`, `sp70` at `0x70($sp)`, `sp30` at `0x30($sp)`, and `sp28`/`sp24` at
`0x28($sp)`/`0x24($sp)`, whereas the saved best put `sp70` at `0x50($sp)` and `sp30` at `0x4C($sp)`.

## Source change and measured result

Combined change (implemented as Rust-only `decomp-repair` family `ido_outparam_array_promote`,
PR RetroReversing/decomp-repair#2884):

1. Promote the address-taken 4-byte scalar `M2C_UNK sp30;` to `M2C_UNK sp30[16];` (inferred from
   `0x70 - 0x30 = 0x40` bytes = 16 words) and replace `&sp30` with `sp30`.
2. Simultaneously strip all 7 `__repair_unused_frame_*` fillers, fold the one-way parameter copy
   (`arg0 = arg0_in`), inline `__base_D_8032B704 = &D_8032B704`, fold the `temp_v0` -> `sp70` relay
   (upgrading `void *sp70` to `u8 *sp70` so pointer arithmetic compiles under IDO), and inline
   redundant m2c temporaries (`temp_a0`, `temp_a1`, `sp28`, `sp24`, `temp_v0_2`, `temp_v1`) that
   each reserve a 4-byte top frame slot under IDO 7.1 `-O2`.
3. Swap `(arg1 != D_8032B704)` to `(D_8032B704 != arg1)` to restore the target's `beql $v0, $t7`
   register order after removing `(*__base_D_8032B704)`.

Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`setup.py try`):
- Saved best (`best.c`): **score 5** (stack offset diffs on `sp70` / `sp30`)
- Clean layout with `sp30[16]` + `temp_v1` kept (`cand1.c`, `cand2.c`): **score 13** (`sp28`/`sp24` shifted down by 4 bytes to `0x24`/`0x20`)
- Clean layout with `sp30[16]` and `temp_v1` inlined (`cand3.c`): **score 5** (all stack offsets exact; 1 regalloc diff `beql $t7, $v0` vs `beql $v0, $t7`)
- Swapping compare operands (`cand4.c` and generated child #2 of `ido_outparam_array_promote`): **score 0 (byte-identical)**

## Failed experiments that would otherwise be repeated

- Growing `M2C_UNK sp30;` to `M2C_UNK sp30[16];` while keeping the 7 `__repair_unused_frame_*`
  fillers and redundant locals inflates the frame from `0x78` to `0xB0` (score 5 -> 25).
- Removing the 7 `__repair_unused_frame_*` fillers while keeping `sp30` as a 4-byte scalar shrinks
  the frame and regresses (score 5 -> 17).
- Adding padding arrays (`pad[0x10]` / `pad[0x20]` / `pad[0x40]`) around `sp70` or `sp30` regresses
  (score 13–25).
- Leaving even a single unused/redundant local (`void *temp_v1;`) reserves an extra 4-byte IDO frame
  slot and shifts the spill slots (`sp28`/`sp24`) down by 4 bytes (score 13).

## Evidence scope

One function (`func_803169EC`, Aero Fighters Assault), verified end-to-end with `fast_judge.py` and
the live app's `compile_and_diff` (revision `d9c82964b01e6d5eb10c`, case `#51539608493`). The
underlying IDO 7.1 `-O2` rule (every declared local reserves a 4-byte top frame slot even when kept
in a register, and stack slots are allocated top-down) is consistent with other Aero Fighters
Assault matches.
