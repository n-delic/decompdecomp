---
title: IDO -O3 printf conversion helper is exact in one unit with its driver, its va_arg steps written with the comma operator
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 412-instruction N64 function in a game whose own code is `ido-5.3 -O1`. It reads `$s0` without setting it, stores `$a1` at
`0x20($sp)`, above its 0x18-byte frame (parameter 2 counted from 0), clears six words of a record, and switches on a
character from `0x45` to `0x78`. That is libultra's `src/libc/xprintf.c`: the `static` conversion routine
`_Putfld(px, pap, code, ac)`. Its one caller, `_Printf`, comes right after it and was already detected as SDK code. An
earlier note said the function could not be matched as C because of `$s0`.

The source change, and the measured result before and after (`fast_judge.py`; the app matched the helper through `suggest`
with `compiler`, `flags` and `source`, for this function only):

- Saved best, a stub, after 60 attempts: 38875 under the project's flags, 9107 under `-O3 -mips2`.
- Both bodies in one source, written from the target, the helper `static`: 1285 for the helper and 140 for the caller.
- The rest of the helper was how `va_arg` is written. `((T *)(ap = E))[-1]` keeps the list in one `$v` register stepped in
  place; `(ap = E, (T *)ap)[-1]` gives each step its own `$tN` and loads a stored-through pointer before the value: 795
  with the plain steps alone.
- A double's step has three arms (list tagged 1, tagged 2, or aligned to 8). With the comma in each, and the aligned arm
  reading the list in another type than the others (`(u32) ap + 7`, or `(char *) ap + 7`, beside `(s32) ap`), the target's
  `or $v1, $v0, $zero` in the slot of the first `beqz` appears: 490 alone, **0** with the plain steps.
- A named temporary for each plain step (`t = E; *pap = t; .. ((T *)t)[-1]`), the rest exact: 625.
- The caller: 140 with the output callback's length parameter as `s32`, **0** as `u32` (`size_t`). The signed test and the
  unsigned argument are then two expressions: `blez $v0`, then `or $s1, $v0, $zero` before the `jalr`.
- ultralib's own file, preprocessed for 2.0G, 2.0I or 2.0L and only renamed: 0 for both functions. Try that first.

Failed experiments that would otherwise be repeated:

- `s - p` as a local, as a difference of `u8 *` or `char *`, or cast to `s32`, with the callback's length still signed:
  140 each time.
- `suggest` refused the exact unit while the caller had its address name in the source and another name in the project
  ("Additional function definitions remain"). Every body of a private unit must have its project name.

What is controlled evidence and what is one function:

One function and its caller; the scores of the `va_arg` spellings are a grid on that one unit with everything else exact.
Why uopt keeps one web or two is read off the output, not the compiler (hypothesis). decomp-repair rules
`va_arg_step_comma_pointer`, `va_arg_step_temp_to_comma` and `callback_length_parameter_unsigned` (#4581).
`app/library_units.py` stops at 400 instructions and wants two calls of a helper, so it never built this unit (on the repair
list). See also `function/ido-o3-static-float-formatter-called-once.md`.
