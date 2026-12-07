---
title: orbit camera scaled angle and literal sink
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 1494-instruction N64 orbit-camera state machine (a 21-entry jump table with five real arms, each computing an
eye point from `__sinf`/`__cosf` of `(yaw + carYaw) * 3.14f / 180.0f`, then a shared tail of `guRotateF`,
`guMtxCatF`, `approxAtan2` and a second orbit at a fixed distance). Its saved best was an empty placeholder built
under the project's `-O2` profile; the nearest matched neighbours (a 1733-instruction sibling camera update among
them) use KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1`. m2c could not draft it because the jump table had no
symbol: the table's words (`read_data` on the `lui/lw` address) gave the arm labels, and m2c ran on the assembly
with a hand-written `.rodata` table.

The source change, and the measured result before and after (scores, the judge used):

Plain C written from the assembly, typed like the sibling (one `Obj`/`Car`/`Cam` record per pointer family, a real
`switch`, `u16` parameter, counters and indices), judged with `fast_judge.py --toolchain gcc-2.7.2-kmc
--replace-flags='-G0 -mips3 -mgp32 -mfp32 -O1'`: 640, register rows only (the angle, a `180.0f` kept across the
calls and the eye coordinate in each other's saved float registers, and one constant zero in the tail).
Two edits, each worse alone:
- `ang = (a[i] + b[i]) * 3.14f / 180.0f; __sinf(ang)` -> `ang = a[i] + b[i]; __sinf(ang * 3.14f / 180.0f)`:
  2474 alone. cse shares the scaled product between the calls again, so the instructions are the same, but the sum
  becomes a short block-local value and the shared product is born at the `mul.s` (hypothesis from the registers).
- `zeroPitch = 0.0f;` moved from before `invLen = 1.0f / invLen; ... lookAngle = approxAtan2(...)` to just before its
  first read: 2785 alone.
Both: 0. Applied with a `compiler_experiments` trial plus `suggest` (per-function profile `-O1`).
decomp-repair `scaled_argument_local_split` emits both as its first child (640 -> 0 from the 640 source).

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` on the 640 source: no improving child within 400 judged (the sink family
`sink_float_constant_past_call` only moves a literal past one call line right after it).

What is controlled evidence and what is one function:

One function. The four sibling camera functions in this game were the cue for `-O1`.
