---
title: a flag local holding m2c's mask select of two constants is u16; element pointer temps are direct element updates (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's sound-level update, 81 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
function's profile, unchanged). Four `s16` parameters: it sets or raises two `s16` channel tables at `[ch]`, returns 1
below a mode, else halves one table's entry, scales the other's by 0x4E and passes a flag
`(-(ch != 0) & 0x220) | 0x20` to one of two sound calls. The target computes the flag into `$t0` and copies it with
`move $a0, $t0` in each `jal`'s delay slot.

The source change, and the measured result before and after (scores, the judge used):

Saved best (m2c's shape: `char` tables, a byte-offset local, pointer temporaries for every element) 665. A rewrite
from the assembly with `s16` tables subscripted `[ch]`, `if (mode < 3) return 1;`, `T[ch] >>= 1;`,
`v = U[ch] *= 0x4E;` and `func_80056004` given the third argument its own C takes, scored 415: every instruction
right, the flag in `$a0` and the rows around it in each other's registers. Declaring the flag `u16` instead of `s32`
(nothing else changed) was exact, 415 -> 0 (fast_judge, then the app's `compile_and_diff`). The ternary
`ch != 0 ? 0x240 : 0x20` is 805 (a branch), so m2c's mask spelling is the source's. A grid of the three statements of
the last block in every order with `s32`/`s16`/`u16` flags: only `u16` reached 0, in every order; `s16` stayed at 415.
Hypothesis, not checked in global.c: as a halfword the argument is a zero-extension, not a plain copy, so the flag
gets no copy preference for `$a0`.

From the saved best instead: the `u16` flag alone 665 -> 410; the library then 240 (`arm_private_rename`) and 135
(`call_arity`). m2c's pointer temporaries over the elements (`p = (s16 *)(D + off); if (*p < x) { *p = x; }`) and the
offset local are only worth anything together: the offset inlined alone 135, the temps inlined with `off` kept 2185,
both 60; the last block's temps as direct compound updates with the call arguments fixed 0.

Failed experiments that would otherwise be repeated:

Earlier agents at 665 tried a `var_v0` return, `(s32)(arg3 << 16) >> 15` for the index, branch orientation and a
`u16` temporary for the loaded value (all 665 or worse). Typing the tables `s16` and subscripting them, without
removing the pointer temps and the offset local, changes nothing (135).

What is controlled evidence and what is one function:

One function. The `u16` step is controlled (one declaration changed, 415 -> 0, and it held in every statement order of
a grid). The library has it as decomp-repair rule `masked_select_local_u16` (#4209); the element-temporary inlining is
repair request 1797918466-3cfe.
