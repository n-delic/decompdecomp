---
title: IDO 7.1 reserves top frame slots for register-kept locals, shifting CSE spills downward
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [frame_copy_local_fold]
---

## Case

An 80-instruction N64 setup function built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` had a saved best at score 2 whose only difference was the stack frame size (`addiu $sp, $sp, -0x48` / `+0x48` vs target `-0x38` / `+0x38`).

The saved best declared four user locals:
- a one-way parameter copy (`u8 * arg0; arg0 = arg0_in;`),
- a dead-store stack local (`u8 *sp34; sp34 = temp_a0;`, never read),
- an address local (`u8 *temp_a0; temp_a0 = arg0 + 0xC24;`) passed to two consecutive calls, and
- a float constant local (`f32 temp_fs1; temp_fs1 = 0.1f;`).

In the target assembly (frame `0x38`), IDO CSE-spills the repeated `arg0 + 0xC24` argument to `0x34($sp)` across the first call (`sw $a0, 0x34($sp)` / `lw $a0, 0x34($sp)`) and keeps `0.1f` in `$fs1` and `1.0f` in `$fs0`.

## Source change and measured result

Removing all four user locals together — folding `arg0` back to `arg0_in`, dropping dead-store `sp34`, and inlining both `0.1f` and `arg0 + 0xC24` directly into the call arguments — dropped the frame from `0x48` to `0x38` and moved the CSE spill to `0x34($sp)`, matching byte-identically:

- Saved best -> all four locals folded/inlined: **score 2 -> 0** (confirmed in `fast_judge` and live app `compile_and_diff`).
- Extended `frame_copy_local_fold` in `RetroReversing/decomp-repair#2870` (`src/modules/frame_copy_local_fold.rs`) to emit a combined sequential clean-local fold (dead-store drop + one-way parameter copy fold + numeric-literal & address local inline); running `decomprepair run frame_copy_local_fold` on the saved score-2 best emits 11 children with child 1 scoring **0** in `fast_judge`.

## Failed experiments that would otherwise be repeated

Under IDO 7.1 `-O2`, every declared user local reserves a 4-byte home slot at the top of the frame even when kept in a register (`$fs1`), which pushes any CSE spill down by 4 bytes:

- Keeping only `f32 temp_fs1 = 0.1f;` (with `arg0_in`, `sp34`, and `temp_a0` removed and `arg0 + 0xC24` inline): frame matches `0x38`, but `temp_fs1` occupies `0x34($sp)` and shifts the CSE spill of `arg0 + 0xC24` to `0x30($sp)` (**score 2**, `fast_judge`).
- Keeping only `u8 *temp_a0 = arg0 + 0xC24;` (with `0.1f` inline and `arg0_in`/`sp34` removed): **score 2** (`fast_judge`).
- Keeping a `f32 one = 1.0f;` local with `0.1f` and `arg0 + 0xC24` inline: frame `0x38`, spill shifted to `0x30($sp)` (**score 2**, prior attempts).

Because every partial subset stays at score 2 (no intermediate score improvement), a single-step greedy search could not reach score 0 without a combined fold.

## Scope

One N64 IDO 7.1 function verified by exact judge (`fast_judge` and live `compile_and_diff`); the extended `frame_copy_local_fold` family is covered by unit tests and `cargo test --release` in `RetroReversing/decomp-repair#2870`.
