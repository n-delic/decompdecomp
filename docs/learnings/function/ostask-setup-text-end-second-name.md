---
title: two-entry OSTask setup loop: the boot text's end has its own symbol name
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An 87-instruction N64 function: creates a message queue, sets the SP event, then fills two 0x40-byte `OSTask` records
in a loop (`addiu $v1, 0x40; slti 0x80`). The target built one data address twice (`lui/addiu $v0` for
`ucode_boot_size = end - start`, and again in `$t5` for `ucode = ...`).

The source change, app judge: saved best 530 under the old flags, 370 with `-g`; typed `D_X[i].field` records in a
`for (i = 0; i < 2; i++)` 310; the size written with a second name of the same address
(`(u32) func_X - (u32) rspboot`, `ucode = D_X`) 0. On the byte-offset saved best the second name alone gives 205
(decomp-repair rule `data_difference_second_name`), the rest being the counter initialised before the hoisted
invariants: the record-array form is what orders it. Without `-g` the final source scores 160.

Failed: `rspbootTextEnd` and `D_X_1` as the second name (the judge does not resolve them, 300);
`*(s32 *)((s8 *)&D + i * 0x40)` with `i < 2` (11197, one pointer per access).
