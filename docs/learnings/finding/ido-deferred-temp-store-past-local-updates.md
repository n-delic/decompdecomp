---
title: IDO 7.1 deferred temp store past local updates allocates $f2 instead of $f16
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

### Symptom and compiler

An N64 IDO 7.1 (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) 79-instruction loop function scored 10 with only two differing register rows: the third `mul.s` and its delay-slot `swc1` used `$f2` instead of the target's round-robin expression temporary `$f16` (`$ft4`):

```c
tmp = p3;
v3 = *(f32 *)(arg0 + 0x138C) * (callee() + half);
i += 0xC;
s1 += 0x1DC;
p1 = (f32 *)((u8 *)p1 + 0xC);
p2 = (f32 *)((u8 *)p2 + 0xC);
p3 = (f32 *)((u8 *)p3 + 0xC);
*tmp = v3;
```

Hypothesis: keeping the multiply result in a user local (`v3`) live across the intervening loop-tail updates causes IDO's allocator to assign `v3` to `$f2` rather than the expression temporary pool (`$f4, $f6, $f8, $f10, $f16, $f18`).

### Source change and measured result

Hoist `*tmp = v3;` above the intervening pure scalar/pointer updates and fold `v3` directly into the store (dropping `f32 v3;`):

```c
tmp = p3;
*tmp = *(f32 *)(arg0 + 0x138C) * (callee() + half);
i += 0xC;
s1 += 0x1DC;
p1 = (f32 *)((u8 *)p1 + 0xC);
p2 = (f32 *)((u8 *)p2 + 0xC);
p3 = (f32 *)((u8 *)p3 + 0xC);
```

IDO still emits `move $s0, $s6` before the call, schedules all five `addiu` updates ahead of the store, places `swc1 $f16, ($s0)` in the `bne` delay slot, and allocates the multiply result to `$f16`.

- Measured with `fast_judge.py` and confirmed byte-identical in the app's judge (`compile_and_diff`): **10 -> 0**.
- Automated in `decomp-repair` as the Rust-only family `temp_store_past_local_updates` (RetroReversing/decomp-repair#2890), which emits this exact transformation as a single child from the saved score-10 source.

### Failed experiments

- Dropping `tmp` and storing directly to `*p3` before the increments (score **250**): IDO folded the store to `swc1 $f16, -0xc($s6)` without `move $s0, $s6`.
- Incrementing `p3` before `*tmp = ...` (score **210**): kept `move $s0, $s6` and `$f16`, but scheduled `addiu $s6, $s6, 0xc` before the call.
- Keeping `v3` inline via `*tmp = (v3 = ...);` (score **10**): still allocated `$f2`.
- Rewriting as a `for (i = 0; i < 10; i++)` indexed struct loop (score **1893**) or `i += 0xC` indexed loop (score **1758**): IDO used a single base pointer with `0x1298($s2)`..`0x12A0($s2)` offsets instead of three separate pointers.

### Evidence level

Controlled single-edit observation on one N64 IDO 7.1 `-O2` loop function (10 -> 0 with only the `v3` hoist/inline applied, verified both by hand and via `decomprepair run temp_store_past_local_updates`).
