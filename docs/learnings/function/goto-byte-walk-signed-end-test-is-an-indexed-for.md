---
title: a byte walk whose end test is slt is a counted for over the subscript
kind: function
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-22
---

A 25-instruction N64 text-width routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: the target walks `$a0` up to
`$a0 + 0x50` with `slt` (signed), breaking on `bltz` after `lbu; addiu -0x20`, with two global pointers loaded once in
front. m2c's `goto` loop over a byte cursor scored 1145 in the app's judge.

The fix: `for (i = 0; i < 0x50; i++) { ch = s[i] - 0x20; if (ch < 0) { break; } width += ...; }`, nothing else changed:
0. The loop pass makes the cursor and end pointer and compares them signed.

Failed: a hand-written pointer loop `for (p = s; p < s + 0x50; p++)` scores 700 (`sltu`, and an entry test).

Controlled: the two rewrites above. One function. decomp-repair `goto_bounded_byte_walk_index_for` (#4736).
