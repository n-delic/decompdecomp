---
title: A placeholder parameter before an address-taken varargs tail points one slot too far (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 23-instruction N64 sprintf-style wrapper, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The target spills
`$a2` and `$a3` into the caller's home (`sw $a2, 8($sp)`, `sw $a3, 0xc($sp)`) before the frame, formats into a
0x100-byte buffer with `vsprintfCore(buf, fmt, args)` (`addiu $a2, $sp, 0x12c`: `$a3`'s home) and passes the buffer
on. The saved best (autopilot) had `(s16 arg0, s16 arg1, s32 arg2, f32 unused_parameter, s32 arg3)` with `&arg3`:
the `f32 unused_parameter` placeholder, put in by the library's `unused_parameter_insert`, took the first variadic
slot, so `&arg3` is 0x130 and neither home is spilled. Score 201.

The source change, and the measured result before and after (scores, the judge used):

Write it as the matched neighbour just after it does: `(s16 arg0, s16 arg1, const char *fmt, ...)` with
`typedef char *va_list;`, `va_start(args, fmt)` as `args = (va_list) __builtin_next_arg(fmt)`. 201 -> 0 (app judge,
`fast_judge.py` and `compile_and_diff`). The minimal edit from the saved best is the same: drop the placeholder and
the last parameter for `...`, and read the tail with `__builtin_next_arg(arg2)`: 0.

decomp-repair rule `variadic_placeholder_tail` (PR #4119) makes that one child.

Failed experiments that would otherwise be repeated:

- Dropping only the placeholder (`s32 arg2, s32 arg3`, `&arg3`): 360. Worse, so a greedy chain never takes it, though
  `variadic_prototype`'s `__builtin_next_arg` child of it is 0.
- `variadic_prototype` on the saved best keeps the placeholder as the last named parameter
  (`f32 unused_parameter, ...`, `__builtin_next_arg(unused_parameter)`): no better than 201.
- `(s32 *) (&arg2 + 1)` in place of `__builtin_next_arg(arg2)`: 220 (the address of a named parameter gives it a
  home of its own; the builtin does not).

What is controlled evidence and what is one function:

One function. The neighbour's matched source (same wrapper with one more fixed parameter) is the control for the
`va_start` spelling.
