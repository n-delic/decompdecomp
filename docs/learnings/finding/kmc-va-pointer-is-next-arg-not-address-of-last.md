---
title: a va_list started with &last + 1 adds a home store; __builtin_next_arg(last) does not (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 26-instruction printf-style wrapper that
formats into a 0x100-byte stack buffer (`vsprintf`-like callee, the va pointer as its third argument) and passes the
buffer on with three leading `s16`/`s32` parameters. The target opens with `sw $a3, 0xc($sp)` BEFORE
`addiu $sp, $sp, -0x120` and passes `addiu $a2, $sp, 0x130` (the caller's first stack argument word) as the va
pointer. KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`. m2c read it as five fixed parameters,
`(s16 arg0, s16 arg1, M2C_UNK arg2, s32 arg3, M2C_UNK arg4)` passing `&arg4`.

The source change, and the measured result before and after (scores, the app's judge):
- m2c's draft, fixed `M2C_UNK arg4` and `&arg4`: 100, only the prologue's `sw $a3, 0xc($sp)` missing.
- `(..., s32 arg3, ...)` with `(&arg3 + 1)` (what decomp-repair `variadic_prototype` writes, right for IDO), or a
  `va_start` defined as `(va_list) &last + sizeof(last)`: 220. The prologue store is there, but `&arg3` makes the
  parameter address-taken, so it also gets a home store of its own after the frame opens (`sw $a1, 0x12c($sp)`, the
  copy in `$a1` for the call).
- `(..., s32 arg3, ...)` with `__builtin_next_arg(arg3)` as the va pointer (GCC 2.7.2's own stdarg.h:
  `va_start(AP, LAST)` is `AP = (__gnuc_va_list) __builtin_next_arg (LAST)`): 0.

Why (read in the compiler's source, config/mips/mips.c `mips_expand_prologue` and expr.c `BUILT_IN_NEXT_ARG`): for a
prototype ending in `...` the prologue stores every argument register from the LAST NAMED parameter's register
(`regno = REGNO (entry_parm) + words - 1`) up to `$a3`, at the caller's home offsets, before the frame. So a spill run
from `$a3` alone means four named parameters, the last of them in `$a3`: here the format, not an unnamed one.
`__builtin_next_arg` expands to `internal_arg_pointer + arg_offset` and takes no address; `&last` does, and an
address-taken parameter is given its own stack home. (The builtin only warns when its argument is not the last named
parameter, or when it has none.)

Failed experiments that would otherwise be repeated: `prove_chain.py --families
varargs_signature,variadic_home_spill,variadic_prototype,raw_store_width` stops at 100. `varargs_signature` treats the
first spilled register as the first unnamed parameter and wants `&arg3`; `variadic_home_spill` gives no child (a run
from `$a3`, a body that is not empty: repair request 1797878634-cb84); `variadic_prototype`'s child is the 220 above.
Repair request 1797899133-75c7 asks `variadic_prototype` for a `__builtin_next_arg(last)` child.

What is controlled evidence and what is one function: one function, one compiler; the three spellings of the va
pointer were each judged on it with everything else unchanged. The spill rule is the compiler source's, and matches
the SN 2.7.2/2.8.1 entries (variadic-tail-spills-argument-registers-before-the-frame, sn272-empty-variadic-stub).
