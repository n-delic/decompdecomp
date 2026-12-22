---
title: a remainder written back into its own parameter keeps the next argument register free (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 75-instruction N64 name builder (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2, the function's own profile): a remainder
of its second parameter by 18 (`arg1 - ((arg1 / 18) & 0xFFFF) * 18`), a halfword table read by an `s16` index, a
mode-dependent index (`arg0 % 21` or a byte table), then `sprintfFormat(arg2, fmt, names[idx], rem)` and
`findAssetByName(arg2, arg3, id, id, 0)`. Every row differed only in registers and order: the target copies `arg1` into
`$t0` (`addu $t0,$a1,$zero` first), saves `arg2` into `$s0` in the prologue and `arg3` into `$s2` in the `bne`'s
delay slot, and sets `$a3` from `$t0` in `sprintfFormat`'s `jal` slot. The saved best had the remainder in `$a3` and
the two saved-register copies the other way round.

The source change, and the measured result before and after (scores, the judge used):

m2c's copy local, `temp_t0 = arg1; temp_t0 = temp_t0 - ...; sprintfFormat(..., temp_t0);`, written back into the
parameter, `arg1 = arg1 - (((arg1 / 18) & 0xFFFF) * 18); ... sprintfFormat(..., arg1);`: 560 -> 0 (fast_judge, then
the app's compile_and_diff: byte-identical). The remainder stays in the parameter's own pseudo, so `arg3` keeps `$a3`
until the branch. decomp-repair `parameter_copy_drop` (already in v0.6.716; `prove_chain.py --families
parameter_copy_drop` makes this one child from the saved best). The app never ran it on the agent-saved seed: repair
list request 1797915202-b9e6.

Failed experiments that would otherwise be repeated:

- The remainder in one statement on the copy, `temp_t0 = arg1 - ...`: 730.
- `return findAssetByName(...)` straight: 860. The `if (r != 0) return r; return 0;` form gives the target's
  `sltu; negu; and`.
- `(u16)(arg1 / 18) * 18` for the mask, or the table read moved first: 560 (no change).
- The index local declared `s16`: 1210. A clean rewrite with typed tables, `arg1 % 18`-free spelling and `s16` id: 1430
  (`lhu` for the `lh`).
- The -O1 profile trial the brief offered already had `arg1` in place and scored 475 there; under the function's own
  -O2 the same body is exact, so judge a "closer attempt under another profile" under the own profile first.

What is controlled evidence and what is one function:

One function. The rule that a parameter modified in place keeps its incoming register's pseudo is the same as in
other entries (`parameter_copy_drop`); the new point is that the edit was a single library child nobody ran on a
32-attempt agent best.
