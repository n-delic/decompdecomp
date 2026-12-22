---
title: A fenced float local stored after a narrow field step is the float store first, unfenced (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 19-instruction N64 leaf of a racing game that steps a car's gear down when a shift timer has run out
(KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2, the function's own profile). The target reads the gear with `lh` for the
guard, loads two floats and compares them, then builds `1.0f` (`lui; mtc1`), reloads the gear with `lhu`, adds,
and stores `sh` (gear) before `swc1` (timer). No frame. The saved best (500) was m2c's draft with a search fence,
`(void)&temp_fv1;`, and the gear store written before the timer store; it compiled an 8-byte frame and kept the
guard's `lh` value as a copy (`move $v1, $v0`) instead of the `lhu` reload.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker), then `compile_and_diff` recorded the match:
- the fence dropped alone: 500 -> 820 (the copy and the frame stay, other rows move);
- the two stores swapped alone (timer store first, fence kept): 500 -> 500;
- both: 500 -> 0.

```c
temp_fv1 = M2C_FIELD(arg0, f32 *, 0x68C);
if (M2C_FIELD(arg0, f32 *, 0x6B4) < temp_fv1) {
    M2C_FIELD(arg0, f32 *, 0x6B4) = (f32) (temp_fv1 + 1.0f);
    M2C_FIELD(arg0, s16 *, 0x442) = (s16) ((u16) M2C_FIELD(arg0, s16 *, 0x442) - 1);
}
```

Why: written first, the float store is a memory write between the guard's read of the gear and the step's read, so
cse no longer treats the step's read as the guard's value and the gear is read again (`lhu`); sched2 then puts the
short integer chain's `sh` before the float add's `swc1`, which is why the target's store order is the opposite of
the source's. The matched gear-up twin in the same file has the same order (float store first), which is where the
fix came from: read a matched twin before searching.

The permuter could not find it: `frame_fence_strip` drops the fence but never with the swap, and `store_target_order`
follows the target's store order, which keeps the gear store first. `prove_chain.py --families all --combine 8` reached
330 at best. decomp-repair rule `fenced_float_store_before_narrow_step` (#4170) emits both edits as one child.

Failed experiments that would otherwise be repeated:

- Keeping m2c's cached guard local (`temp = F(0x442); if (temp >= 2)`) is not the problem: with the fence dropped and
  the stores swapped it is exact too.
- A separate `s32` intermediate for the decremented gear with the original store order: 720.

What is controlled evidence and what is one function:

One function, but every edit was measured alone and together with the app's judge, and the matched twin confirms the
store order. The cse mechanism is inferred from the diff (the copy versus the reload), not from a dump.
