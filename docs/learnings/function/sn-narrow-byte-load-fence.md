---
title: Fence only the first of two adjacent byte snapshots
kind: function
compiler: SN GCC 2.7.2 as0004
evidence: controlled
date: 2026-12-05
---

An N64 function loaded two adjacent bytes from an input record and initialized a two-byte stack array before using the input in a guarded block. The target placed both byte loads before the first stack write and placed the zero-byte write in the null guard's delay slot.

The prior source scored 230 under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`. With the applied profile `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`, the same source scored 30. Its `do { } while (0)` enclosed both byte loads and both array writes. Closing the fence after the first load made the linked output byte-identical. Swapping the two byte declarations alone scored 30. Both edits together scored 0.

The Rust-only `narrow_first_byte_load_fence` family preserves declaration order and moves only the closing fence. Its generated C was independently verified at score 0, with the adjacent target loads and the stack-byte delay slot used as evidence. The compiler pass responsible for the scheduling response remains a hypothesis.
