---
title: libultra osMotorInit matches only in one -O3 unit with its static _MakeMotorData, whose arguments arrive in $s1-$s3
kind: function
compiler: ido-5.3 -O3 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 102-instruction N64 function (an older libultra `osMotorInit`: `pfs->activebank = 0x80`, a 32-byte buffer of 0x80
written to block 0x400 twice on `PFS_ERR_NEW_PACK`, read back, `temp[31] != 0x80` gives 0xB, then the start/stop buffers
filled with 1 and 0 and `_MakeMotorData` called twice with 0x600). Its callee, the 81-instruction `_MakeMotorData`, was
set aside as assembly: it reads `$s1`-`$s3` it never sets, and the caller saves `$s0`-`$s4` and passes `channel` in
`$s2`, 0x600 in `$s3`, the buffer in `$s1` and the `OSPifRam *` in `$a1`. The function's profile said ido-7.1 -O2 -mips2,
the compiler map ido-5.3 -g3 -O1 -mips1; the saved best was 3848.

The source change, and the measured result before and after (scores, the judge used):

Both routines in one source, `_MakeMotorData` `static` and first, under ido-5.3 -O3 -mips1: **0** for both
(`fast_judge`; the app matched `osMotorInit` with `suggest(function, compiler, flags, source)`). This version of
`_MakeMotorData` clears the 15 `ramarray` words, sets `pifstatus = 1`, fills an `__OSContRamReadFormat` on the stack,
writes `channel` zero bytes only `if (channel != 0)`, copies the record by value and ends with 0xFE. `OSPfs` needs its
`label[32]` (`activebank` at 0x65).

Failed experiments that would otherwise be repeated:

ido-5.3 and ido-7.1 -O3 -mips2: 370 (the `lw $at; nop; swl` of the record copy says -mips1). The first unit had an `OSPfs`
without `label[32]`: 150, one row (`sb 0x45` for `0x65`).

What is controlled evidence and what is one function:

One function. The rule that -O3 gives a `static` helper its arguments in the callers' registers is
`function/ido-o3-static-decode-chunk-saved-register-arguments.md`; this is the same in the controller library.
