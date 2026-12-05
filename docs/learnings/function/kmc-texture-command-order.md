---
title: Preserve operand order in the final two-word texture command
kind: function
compiler: KMC GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

An N64 graphics routine wrote two words of a texture command. Each word combined a texture constant with a coordinate field. Under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`, the saved source scored 20. Wrapping only the second word's final OR and store in a one-shot `do { } while (0)` fixed two placement differences and scored 10.

The exact source widened an invariant `u8` into a `u32`, shifted it right by eight, and added the resulting zero to both texture constants. It also staged the second word's masked coordinates in a separate unsigned local and removed the earlier wrapper. The linked judge then scored 0. The actual word values and their store order stayed the same. The widened byte contributes no bits to either constant.

The proposed explanation is that the loop pass treats the constants as invariant expressions before the compiler eliminates the zero. That changes operand selection for the final OR. The exact linked result is verified, while the pass ordering remains a hypothesis. The zero terms are case-specific source scaffolding.
