---
title: IDO -O3 static helper that reads $s0..$s6 without setting them is C, exact in one unit with its caller under -mips2
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 75-instruction N64 function in a game whose own code is `ido-5.3 -O1 -mips1`. It reads `$s0`, `$s1`, `$s2`, `$s4` and
`$s6` without ever setting or saving them, stores `$s3` and `$s5` at `0x2C($sp)` and `0x28($sp)` (above its own 0x18-byte
frame) and sign-extends both with `sll 16; sra 16`. An agent's verdict was "not C". It is C: IDO's `-O3` gives a `static`
function's arguments whatever registers suit the callers of its file. The two stores are the argument homes and name the
parameters: `(0x28 - 0x18) / 4 = 4` and `(0x2C - 0x18) / 4 = 5`, the fifth and sixth, both `s16`. The function is the audio
library's `_decodeChunk` (`src/audio/load.c`), and its one caller is `alAdpcmPull`, which library detection had named.

The source change, and the measured result before and after (scores, the judge used):

- Saved best, an m2c draft of a `(void)` function with unset `saved_reg_sN` locals, 55 attempts: 4858.
- The library's published bodies of the helper (`static`, under its project name) and of `alAdpcmPull`, unchanged, with
  their types and macros in one source, `ido-5.3 -O3 -mips2`: **0** for both bodies (`fast_judge.py`), and the app matched
  the function from it (`suggest` with `compiler`, `flags` and `source`), for this function only.

Failed experiments that would otherwise be repeated:

- The same unit under `ido-7.1 -O3 -mips2`: 20 (the two sign extensions are done in place). `ido-5.3 -O3 -mips1`: 120.
  `ido-5.3 -O2 -mips2`: 3583.
- The project's `-mips1` says nothing about the library: SGI built the audio code `-mips2`. `app/library_units.py` builds
  this very unit from the detected caller, but keeps the project's `-mips1` and so judges it at 120 (on the repair list).

What is controlled evidence and what is one function:

One function. That `-O3` picks a static helper's argument registers from its callers is
`finding/ido-o3-ipra-static-leaf-regalloc.md` and `function/ido-o3-ipra-bnkf-patch-inst.md`; arguments in saved registers,
and reading the parameters' positions off their homes, are what this adds.
