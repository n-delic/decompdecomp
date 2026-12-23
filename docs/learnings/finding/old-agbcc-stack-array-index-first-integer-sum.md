---
title: old_agbcc adds a stack array's index first only when the sum is integer (GBA EEPROM read, 5 -> 0)
kind: finding
compiler: old_agbcc -mthumb-interwork -O1
evidence: observation
date: 2026-12-23
---

A 92-instruction GBA SDK EEPROM read (`old_agbcc -mthumb-interwork -O1`; `-O2` does not reach it) with a stack buffer
`u16 buffer[0x44]` and `ptr = buffer + cfg->width + 1;`. The target computes `lsls r0, r1, #1; mov r4, sp;
adds r2, r0, r4; adds r2, #2`: the scaled index is the first operand. Every pointer spelling tried adds the frame base
first (`adds r2, r4, r0`), scored 5 by the app's judge: `buffer + w + 1`, `w + buffer + 1`, `&buffer[w] + 1`, a
`(u8 *)` base, the array as a record member.

Exact (0): the sum through a named integer offset,
`off = cfg->width * sizeof(*buffer); ptr = (u16 *)(off + (u32) buffer) + 1;`.

Failed: the same integer sum written inline, `(u16 *)(cfg->width * 2 + (u32) buffer) + 1`, scored 380 (the byte is
loaded into another register and copied); `&buffer[w + 1]` scored 210.

The rest of the match was a typed rewrite of m2c's draft (one `u16` buffer for its split frame cells, `*ptr--`,
`u8` loop counters): saved best 1830, then 5 at the first compile under `-O1`. One function. The last step is the
decomp-repair rule `thumb_local_array_index_first` (#5170).
