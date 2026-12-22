---
title: A top-stepped guarded do/while is a for loop, and its call buffer is 8 bytes smaller (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

An N64 spark emitter (117 instructions), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The draft had
`i = 0; if (n != 0) { do { i += 2; i--; ...calls... } while (i < n); }` and `u8 sp10[0x14]`, a `f32[3]` scratch
vector passed to calls.

The saved best scored 2 under `-g` (162 without it): one spill slot at `sp+0x2c` where the target has `0x24`.
`for (i = 0; i < n; i++)` alone scored 28, `f32 sp10[3]` alone 26, both together 0. The frame of 0x68 holds the
12-byte vector and two 8-byte reload slots, the second unused in the code (hypothesis: a pseudo the compiler
deleted keeps its reference count, as in `call_buffer_stale_slot_trim`).

Not helpful: `i++` in the do/while (81), typed pointer spellings of the element addresses (no change).

Library rule: decomp-repair `guarded_top_step_do_while_for` (#4482). Controlled on this one function.
