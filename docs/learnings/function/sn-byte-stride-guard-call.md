---
title: Keep an unsigned byte index live through a guarded call
kind: function
compiler: SN GCC 2.7.2
evidence: verified
date: 2026-12-05
---

A 113-instruction N64 function loaded a byte into `a0` and built a scaled offset in another register. Two byte reads used the offset. Conditional branches guarded a call, and the raw byte remained in `a0` through the call's delay slot. The callee read that argument. The saved C had a void parameter list and declared the offset in a temporary also assigned in a sibling branch.

The exact profile was `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. Capture the unsigned byte in a fresh block-local `s32`, initialize a separate block-local `s32` with its constant stride, and use that offset for both guarded address reads. Change the callee's parameter list to one `s32` and pass the unscaled index. Keep the sibling branch's uses of its original temporary.

The linked judge improved from 15 to 0 with that combination. Passing the byte while retaining the old offset local scored 240. Reusing the sibling temporary scored 215. The Rust-only `scoped_byte_stride_argument` family reproduced the exact result in an isolated replay. The source change is verified for this function. The compiler's reason for preferring those registers remains a hypothesis.
