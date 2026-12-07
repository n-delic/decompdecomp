---
title: Keep the shifted word and its copy distinct in two parser arms
kind: function
compiler: SN GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

A 37-instruction N64 parser shifted its accumulator by four before classifying each input byte. The first successful arm added a bias to the shift destination and jumped to the loop step. The other arm added its bias to the accumulator's delay-slot copy. The saved source emitted the first arm's operand register for both additions.

Under `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`, spelling the first copy as `((u32)shifted >> 4) << 4` and removing a second copy on the alternate path improved the linked score from 5 to 0. The four low bits were already zero, and the first arm jumps over the second copy. Normalization alone scored 725. Removing the redundant copy alone scored 455.

The Rust-only `normalized_shift_copy_at_branch` family reproduced the exact source change and was independently replayed. The compiler's treatment of the two source roles remains a hypothesis.
