---
title: agbcc_arm writes wrong float and double pool words on 64-bit hosts
kind: finding
compiler: agbcc_arm (pret/agbcc da598c1) -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: functions using `float` and `double`
literals (1e300, -1e300, 2.5, 0.1, 1.0/3.0, 3e38f, -3e38f, a denormal), compiled with pret's Linux release and the
unmodified native Mac build, both 64-bit programs. In a function's literal pool the high word of every `double` came
out as 0 or leftover bytes (2.5 as `.long 0x0, 0x0`) and a `float` as `.word 0x0`. Initialised static data was right.

The mechanism: gcc_arm's HOST_WIDE_INT is 32 bits (config/i386/xm-i386.h), a CONST_DOUBLE keeps its value in two
operand slots, 8 bytes each on a 64-bit host, and varasm.c, emit-rtl.c, real.h, config/arm/arm.c and the
consttable_4 / consttable_8 patterns of config/arm/arm.md copy 8 contiguous bytes from the first slot.

The source change, and the measured result before and after (scores, the judge used): copying one HOST_WIDE_INT per
slot (`toolchains._AGBCC_ARM_EDITS`) gives the IEEE words for every constant above, read from the compiler's assembly.
agbcc and old_agbcc don't differ from the release (docs/learnings/experiment/agbcc-native-arm64-build.md).

Failed experiments that would otherwise be repeated: fixing only the .c and .h sites changed nothing in the pools:
arm.md's two patterns print them.

What is controlled evidence and what is one function: the constants above, before and after. pret's release still has
the bug, so Linux and Windows installs do. No game function has been matched with a floating-point literal.
