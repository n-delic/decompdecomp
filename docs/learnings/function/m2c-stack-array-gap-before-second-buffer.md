---
title: m2c stack array gap before second buffer
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function looked like: an N64 racing game's vehicle draw callback (173 instructions). The m2c draft declared
two byte arrays named for their stack offsets, `u8 sp10[0x60]; u8 sp80[0xA8];`. The first ends at 0x70, so the second
sat there, not at 0x80. Under the function's own flags (no `-g`) the draft scored 641.

The source change and result: adding `-g` to the profile (the matched neighbours have it) gave 1, the one row being
`addiu $s0, $sp, 0x80`. A 0x10-byte unused array between the two, with the second shrunk to 0x98, gave 0.
The matched sibling draw callbacks declare the same pad. The app's judge recorded it for this function only.

Failed: the pad without shrinking the second array (14: the frame grows 16 bytes).

Controlled: decomp-repair rule `m2c_sp_array_gap_pad` makes the change from the draft (child judged 0 under `-g`) and
makes nothing when a scalar sits between the arrays. The `-g` and pad observation is one function.
