---
title: ido o2 stored field constant return
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function & Compiler
- `aero-fighters-assaul` `func_802E809C` (39 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; identical output under `ido-5.3 -O2`).
- Saved best (score `400`, 2 differing instructions) already matched the frame (`0x28`), `beql`/`bnel` delay-slot `sb $zero, 0x7D0($s0)` exits, and `sw $a0, 0x20($sp)` spill. Only the two return instructions differed:
  - Target: `andi $v0, $zero, 0xff` and `andi $v0, $t8, 0xff`
  - Saved best: `move $v0, $zero` and `addiu $v0, $zero, 1`

## Source Change & Measured Result
- In the saved best, both return sites returned masked constants (`return 1 & 0xFF;` and `return 0 & 0xFF;`) immediately after storing `1U` / `0U` into `M2C_FIELD(arg0, u8 *, 0x7D0)`.
- Replacing each constant return with a read-back of the just-stored `u8` field (`return M2C_FIELD(arg0, u8 *, 0x7D0);`) — or `return M2C_FIELD(arg0, u8 *, 0x7D0) = 0;` on the else path — causes IDO `uopt` to forward the stored register (`$t8` / `$zero`) and keep the `u8` zero-extension `andi $v0, $t8, 0xff` / `andi $v0, $zero, 0xff` (hypothesis, unconfirmed in proprietary IDO source).
- Measured with `fast_judge.py` and verified byte-identical in the app (`compile_and_diff`):
  - Saved best: `400`
  - One return rewritten: `200`
  - Both returns rewritten: `0` (byte-identical)

## Failed Experiments
- Changing return type between `u8` and `s32` while keeping `return 1 & 0xFF;` / `return 0 & 0xFF;`: `400` (IDO constant-folds both).
- Introducing a `u8 ret = 1; ... return ret;` local: `400` (IDO still constant-folds the local).
- Assigning `ret = (M2C_FIELD(arg0, u8 *, 0x7D0) = 1);` before the `0x7D1..0x7D3` stores: `280` (emits `andi $v0, $t8, 0xff` too early, before the trailing byte stores).
- Hoisting `return arg0[0x7D0];` after `if (...) { ... } else { arg0[0x7D0] = 0; }`: `1182` (emits a shared `lbu $v0, 0x7d0($s0)` in the epilogue instead of `andi` in each branch).

## Automation & Scope
- Added Rust-only `decomp-repair` family `stored_field_constant_return` (RetroReversing/decomp-repair#3761). Starting from `func_802E809C`'s saved best (`400`), `decomprepair run stored_field_constant_return` emits child 0 (`0`), child 1 (`200`), and child 2 (`200`).
- One-function observation; siblings `func_802E8138`, `func_802E81D4`, and `func_802E8270` in the same file share the exact same 400-score `andi $v0, $zero/$t8, 0xff` diff.
