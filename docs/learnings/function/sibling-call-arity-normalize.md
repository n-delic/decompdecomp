---
title: Sibling call arity normalization and synthetic unused_parameter removal
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-17
---

## Function and symptom

95-instruction N64 audio-thread loop (`aero-fighters-assaul/func_80204C90`), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, stuck at
saved score 135.

The saved best already matched the frame (`0x60`), stack slots (`sp54` at `0x54`, `sp48` at
`0x48`), callee-saved registers (`s0`-`s7`, `fp`), and switch layout, but had accumulated three
mutually-interfering search artifacts:

1. A synthetic `f32 unused_parameter` in the signature (`void func_80204C90(s32 arg0, f32 unused_parameter)`),
   causing IDO to spill `$a1` at `0x64($sp)` instead of `$a0` at `0x60($sp)`.
2. A stray leading `arg0` prepended to the first `osRecvMesg` call (`osRecvMesg(arg0, gAudioSyncMesgQueue, &sp54, 1)`),
   shifting its arguments into `$a1..$a3` instead of `$a0..$a2`.
3. A missing trailing `1` on the second `osRecvMesg` call (`osRecvMesg(gAudioCmdMesgQueue, &sp54)`),
   whereas the third `osRecvMesg` call in the same function had the canonical 3-arg form
   `osRecvMesg(gAudioMesgQueue, &sp54, 1)`.

## Source change and measured result

Measured with the app's exact judge (`fast_judge.py` and `setup.py try`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best: **135** (5 regalloc, 1 operand, 1 missing, 1 different).
- Normalizing the two broken `osRecvMesg` calls alone (dropping leading `arg0` and appending `, 1`): **130**.
- Normalizing the two broken `osRecvMesg` calls **and** dropping `f32 unused_parameter`: **0 (byte-identical)**.

Automated in Rust-only `decomp-repair` family `sibling_call_arity_normalize`
(`RetroReversing/decomp-repair#3587`), which normalizes inconsistent sibling call arities to a
canonical arity `n >= 2` (dropping a stray leading parameter from `(n + 1)`-arg calls and
appending a shared simple trailing argument from `n`-arg calls to `(n - 1)`-arg calls) and emits
the combined child that also drops any unused `unused_parameter*` from the function signature.

## Failed experiments

- Rewriting the function from scratch without the saved best's `s32 pad_x` and loop structure
  regressed to 2020-2344 (multiple prior sessions) because IDO's local slot layout and CSE of
  `gAudioCmdMesgQueue` diverged.
- Running `unused_parameter_drop` alone leaves the two broken `osRecvMesg` calls in place.

## Scope of evidence

Single-function observation on `ido-7.1 -O2`; the combined repair family
`sibling_call_arity_normalize` is compiler-independent and verified to take the saved best
directly from 135 -> 0 in one step.
