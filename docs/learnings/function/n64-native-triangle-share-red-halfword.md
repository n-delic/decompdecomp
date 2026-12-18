---
title: Sharing an RGB565 red halfword with a native triangle arm
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

A MIPS N64 renderer decoded the third vertex's red channel into a private `u16` before shifting it into the packed red and green output. Another arm used a function-scope `u16` for the same channel. The profile was `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Reusing the other arm's `u16` for the decode and ensuing pack brought the linked-byte score from 25,601 to 25,521. The explicit `u32` cast at the left shift stayed in place, and the stack frame stayed at 0x198 bytes. An independent compile and link reproduced every recorded instruction row.

Reusing a different halfword for the second green channel improved several exact loads and shifts on the same parent and raised the total score to 26,080. Compare the full linked result when a reuse changes register allocation across the arm.

These results come from one renderer function. The Rust regression checks the emitted source and rejection of escaped slots, reads before initialization, and incoming jumps.
