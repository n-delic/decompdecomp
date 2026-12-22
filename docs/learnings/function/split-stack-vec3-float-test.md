---
title: A vec3 delta m2c split into f32 sp10 and s32 sp18 is one f32[3]
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 30-instruction N64 function: a vec3 subtraction into a stack vector, then a call when its x or z is nonzero.
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the project's flags plus `-g`). m2c drafts the vector as
`f32 sp10;` (address passed to the call) and `s32 sp18;`, both compared with `0.0f`.

The source change, and the measured result before and after (scores, the judge used):
`f32 delta[3];` with `delta[0]` and `delta[2]` tested: the app's judge records 0 (the saved best was 642 under
plain `-O2`, 632 for the old draft under `-g`). Rule `m2c_split_stack_vec3_float_test` (decomp-repair #4604)
takes the original draft to 0 in one step (isolated judge).

Failed experiments that would otherwise be repeated:
- The clean source under `-O2` without `-g`: 160 (order and one missing `nop`).
- Retyping `sp18` to `f32` alone: 1124, worse than the draft. The greedy chain never takes it, although
  `addressed_frame_record` reaches 0 from that child.
- `addressed_frame_record` on the draft as is: 110 (the z member stays `s32`, one extra `cvt.s.w`).

What is controlled evidence and what is one function:
The measurements are on one function. That `lwc1` without a `cvt.s.w` means a float slot is general.
