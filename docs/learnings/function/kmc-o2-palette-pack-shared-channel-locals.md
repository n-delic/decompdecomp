---
title: KMC GCC 2.7.2 -O2 palette updater, colour packs through shared channel locals
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 297-instruction N64 palette updater (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`): it steps a global pulse
value, takes two palettes from a lookup call's result (`->pal` at offset 0x14), and in six loops writes
`pal[i] = ((c.r + k) << 11) | ((c.g + k) << 6) | ((c.b + k) << 1) | 1` (GPACK_RGBA5551) over entries 0x81..0x92,
picked by two switches on a mode global. The saved best (m2c's draft, 4480) had pointer walks beside separate
counters and the colour global read through `M2C_FIELD`.

Reading the target first settled three types: the pulse value is loaded once before each loop while the colour's
three words are loaded inside it, so the colour is a record (`MEM_IN_STRUCT_P` stores through `pal[i]` conflict
with record reads, not with a plain scalar global), the lookup returns a record pointer, and the call's fifth
argument is real (`sw $s0, 0x10($sp)` with `$s0 = 1` reused for `D == 1`).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`), confirmed in the app:
- m2c's draft 4480 -> a structured rewrite from the target (indexed `for` loops, typed records, the call's result
  `->pal`): 2170. The loop form carries most of it: putting m2c's walk back into the final source costs
  2170 -> 5045; the record type and the pulse step's temporaries cost 0 and 210.
- The pack's three channels in locals, `r = c.r + k; g = ...; b = ...; pal[i] = (r << 11) | (g << 6) | (b << 1) | 1;`:
  all three loads and adds then come before the shifts, as in the target. Block-local per loop 210 (180 with the
  limit below fixed); one set of locals in the function's outer scope, assigned in every pack statement (the plain
  loops too: `r = c.r;`): 30.
- The last rows were the limit's register (`$a0` for `$v1`): m2c's `n = 5; if (!A) { n = 4; if (B == 2) { ... } }`
  written as `if (A) n = 5; else if (B != 2) n = 4; else if (c == 7 || c == 12 || c == 13 || c == 14 || c == 15)
  n = 2; else n = 1;` (a ternary is the same): 30 -> 0. decomp-repair `default_into_else` already does it.

Library: decomp-repair #4523 `counted_pointer_walk_subscript` (m2c's draft 4480 -> 3395; the library's own families
continue to 2320) and #4518 `pack_channels_shared_locals` (2170 -> 30), then `default_into_else` (30 -> 0).

Failed experiments that would otherwise be repeated:

- Pack spellings with no locals: the pulse value first (`k + c.r`) 3130, the terms reversed 5810, `* 2` or a `u16`
  cast 2170; an inline `pack()` helper 210 to 7970 depending on parameter types.
- Locals for only one or two channels: 810 to 3910. Local types `u16`, `s16`, `u32` the same as `s32`; `u8` worse.
- Declaration order of the function's locals, and `n` sharing another local's name: no change at 30.
- `n = 1; if (...) n = 2;` 335; a `switch` on the colour index 2203; the whole limit inline in the compare 3150.

What is controlled evidence and what is one function:

One function. The `MEM_IN_STRUCT_P` reading of which loads stay in the loop is a hypothesis from GCC 2.7.2's
`true_dependence`, not traced in the compiler's dumps here.
