---
title: a byte accumulator's digit term cast to u8 in a printf-style formatter (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A small formatter (224 instructions: width digits, `%d %f %s %u %x`), judged by the app.

- `width = width * 10 + (u8) (*fmt++ - '0');` with `u8 width`: the target forms `addiu rD, c, 0xD0` in its own
  register before the multiply. Without the cast, 1035; without the parentheses too, 435.
- The pad character is a `u8` local set by `(-pad & 0x30) | 0x20` (`s32`: 515); `pad ? '0' : ' '` adds `sltu`.
- `while (width-- != 0)` over the byte after `width -= strlen(str)` (m2c's masked guard and `do`: 210).
- `if (c != '%') { copy } else { ... }` (the other order: 565).
- `va_arg` for int, pointer and double, written as the macro expands, was right from m2c's draft shape.

Each of the first four steps is a decomp-repair rule (PR 5185). One function.
