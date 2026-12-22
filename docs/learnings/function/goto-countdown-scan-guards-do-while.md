---
title: A table scan m2c leaves as a goto loop is guards plus a post-decrement do-while (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 49-instruction N64 sound-slot lookup (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`). The target has
`bnez` (count not zero) with `li $a1, 0xA` in its slot, a `j` to the unlock call, then the found arm (`jal`, `j`,
`li $v0, 1`) placed before the loop top, and the loop ends `addu $v0, $a1; bnez $v0; addiu $a1, -1`. m2c drafts it as
a goto loop inside nested guards, and passes the two counters to the unlock calls (the callee takes none).

The source change, and the measured result before and after (scores, the judge used):

Guard-return `if`s for the two global tests (`&&` for the pair), `if (count == 0) { unlock(); return 0; }`, then
`do { if (flags & 1) { count -= 1; if (tag == arg) { unlock(); return 1; } if (count == 0) { break; } } p += stride; }
while (limit-- != 0);` and `unlock(); return 0;`, with no arguments on the calls. The app's judge: 790 -> 0.
decomp-repair rule `goto_countdown_scan_return` makes it from the draft in one child.

Failed experiments that would otherwise be repeated:

Arguments dropped alone: 790. Guard copy and do-while inside the draft's nested guards: 540 (with `goto` to the
final return: 1000; `shared_return` then reaches 0). A `while` or `for` loop with the count test at the top: 1060-1515.
The exact shape with the two counter arguments kept: 1227.

What is controlled evidence and what is one function:

One function.
