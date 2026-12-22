---
title: IDO -O3 static float formatter called once is exact as its library file's unit, though library_units skipped it
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 346-instruction N64 function in a game whose own code is `ido-5.3 -O1`. It reads `$s0`..`$s4` without setting them and
stores `$s4`, `$s3` and `$s2` at `0x1C`, `0x24` and `0x28($sp)`, above its 0x18-byte frame. By `(offset - frame) / 4` those
are parameters 1, 3 and 4 counted from 0 (`char`, `short`, `short`). It compares a character with `0x66`, `0x67` and `0x47`,
a flags word with `8` and `0x14`, and divides by 1000, 100 and 10. That is libultra's `src/libc/xldtob.c`: the `static`
`%e`/`%f`/`%g` layout routine `_Genld(px, code, p, nsig, xexp)`. Its one caller, `_Ldtob`, comes right after it, and library
detection had already named that caller. An earlier agent had recorded the helper as hand-written assembly, because of the
register arguments.

The source change, and the measured result before and after (scores, the judge used):

- Saved best, a stub, after 65 attempts: 32520 under the project's flags, 19271 under `-O3 -mips2`.
- The published bodies of `_Ldtob`, `_Ldunscale` and `_Genld` in one source, the last two `static`, under the project's
  names and `ido-5.3 -O3 -mips2`: **0** at the first compile, for the helper and for the caller (`fast_judge.py`). The app
  matched the helper from it (`suggest` with `compiler`, `flags` and `source`), for this function only.
- ultralib's own file, preprocessed for 2.0I and only renamed: 0 for both as well.

`_Ldunscale` is small and called once, so IDO inlines it and leaves an empty `jr $ra; nop` between the other two. `_Genld`
is also called once but is too large to inline, so a `jal` stays. "Called once" does not mean "inlined": the caller's
`jal` to the open function is the evidence.

Failed experiments that would otherwise be repeated (the same source each time):

- `ido-7.1 -O3 -mips2`: 5235 for the helper, 3425 for the caller. `ido-5.3 -O3 -mips1`: 4680. `ido-5.3 -O2 -mips2`: 6024.
- The helper without `static`: 6950, with `$a` register arguments. The file's `static` matters.

What is controlled evidence and what is one function:

One function and its caller. `app/library_units.py` could not reach it: it wants two calls of a static helper, its
neighbour trial drops the exported caller, and a caller known only by its signature carries no source file (on the repair
list). See also `function/ido-o3-static-decode-chunk-saved-register-arguments.md`.
