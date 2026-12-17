---
title: Cycling three halfword carriers in a native draw
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native quad kept the first blue, second green and second blue
components live in distinct halfwords. Each value fits both signed and
unsigned halfwords. Moving the three values together into existing
locals gave each component its target stack home. The stores to
0xa6, 0xb6 and 0x166 matched exactly, and two later loads used the
correct offsets with register differences still present.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the 0x198-frame
candidate initially scored 35,962. Capturing raw blue bits at the same
point and packing them at the final color store scored 35,872.
Reassigning the three color locals then scored 35,859, improving the
recorded 35,863 result from a 0x1a8 frame.

The `capture_native_blue_before_packing` repair checks for a private
staged word with one consumer. The `cycle_native_blue_green_stack_carriers`
repair verifies the bounded decodes and their uses and checks that the
extra halfword is idle in the affected draw arm.

Two earlier changes established the smaller frame. Reusing an idle
unsigned halfword for the red value consumed by native fog and color
packing changed the frame from 0x1a0 to 0x198. It raised that candidate's
score from 35,960 to 36,455. The later change to the third vertex kept
the raw depth in the same halfword and negated it at the existing
store, lowering a subsequent 36,405 candidate to 35,997 in the
same 0x198 frame. Both changes preserve the data and addresses seen
by each output store.

The corresponding repairs are `reuse_idle_native_fog_red` and
`capture_native_depth_before_negation`.
