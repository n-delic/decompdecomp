---
title: SN GCC 2.7.2 schedules a normalized texture store differently inside a single-iteration scope
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A projected vertex path wrote Y, S, and T in that order in C. The S value passed through an inline halfword normalizer. The compiler placed the two texture stores before Y in the emitted code.

Wrapping only the S assignment in a `do { ... } while (0)` block kept the same C calculations and writes and emitted the target Y, S, T order. The app judge saved the change at 66,901, down from 66,940. Both candidates emitted 11,787 instructions and retained a 0x190-byte frame.
