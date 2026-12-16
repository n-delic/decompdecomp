---
title: IDO 7.1 excess 8-byte frame from unused shadowed local plus block-scoped equality-chain temporary
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-16
families: [shadowed_local_switch_trim]
---

## What the function looked like

`aero-fighters-assaul` `func_802A8148` (N64, 146 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 2) matched all 144 body instructions identically and differed only on the
prologue/epilogue stack frame size (`addiu $sp, $sp, -0x40` / `0x40` vs target `-0x38` / `0x38`),
with the `a1` spill at `0x20($sp)` already matching the target.

The source contained two unnecessary 4-byte locals:
1. A top-level `s32 *obj;` completely shadowed by an inner `s32 *obj;` inside `if (arg0[0x3624] != 5)`.
2. A block-scoped equality-chain temporary `{ s32 st = D_8032AA80; if (st == 0xC || st == 0xD || st == 0xE) { ... return; } }`.

## Source change and measured results

Measured with `fast_judge.py` and verified byte-identical via `compile_and_diff` (`setup.py try`,
revision `ea9414a625d52261dbf2`):

- Baseline saved best: **score 2** (frame `0x40`, spill `0x20($sp)`).
- Drop unused shadowed outer `s32 *obj;` alone: **score 4** (frame stays `0x40`, spill shifts `0x20($sp)` -> `0x24($sp)`).
- Rewrite `{ s32 st = D_8032AA80; if (st == 0xC || st == 0xD || st == 0xE) { ... } }` to `switch (D_8032AA80) { case 0xC: case 0xD: case 0xE: ... }` alone: **score 4** (frame stays `0x40`, spill shifts `0x20($sp)` -> `0x24($sp)`).
- **Combined** (drop unused shadowed outer `s32 *obj;` + `switch (D_8032AA80)`): **score 0** (frame `0x38`, spill `0x20($sp)`, 146/146 exact match).
- Alternate combined edit (drop unused shadowed outer `s32 *obj;` + inline `mode`): also **score 0**.

Hypothesis (unconfirmed in IDO source, which is proprietary): under IDO 7.1 `-O2`, each declared
scalar local reserves a 4-byte stack home slot and the total frame size is rounded up to an 8-byte
boundary. Removing only one 4-byte local reduces the locals area from `0x20` to `0x1C` bytes, which
still rounds up to `0x40` and shifts the active spill slot up by 4 bytes (`0x20` -> `0x24`). Removing
two 4-byte locals together drops the locals area to `0x18` bytes, shrinking the frame to `0x38` and
keeping the spill at `0x20($sp)`.

Implemented as the Rust-only `decomp-repair` family `shadowed_local_switch_trim`
(RetroReversing/decomp-repair#3479), which emits the combined edit first (child 0 -> score 0 on
`func_802A8148`).

## Failed experiments

- Narrowing `s32 st` to `u8 st` alone (score 2) or with `drop_outer_obj` (score 4): IDO still
  reserved a 4-byte slot.
- Reusing `a1` or `mode` for `st` (scores 25 and 40) or inlining `D_8032AA80` in the `if` chain
  (score 25): altered register allocation (`$v0`/`$v1`).
- Adding `register` to `mode`/`a1` with `drop_outer_obj` (score 4): did not shrink the frame.
- Dropping the `do { ... } while (0)` fence on `obj` (score 59): altered register allocation.

## Scope

Single-function observation on `func_802A8148`, verified with `fast_judge.py` and the live app
judge; the IDO frame-alignment explanation is a hypothesis.
