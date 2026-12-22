---
title: m2c's guarded goto loop over parameter cursors is a pre-test for indexing the parameters (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 128-instruction N64 leaf (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile) that sets three
halfwords of a record header from optional arguments, looks up a 32-byte item through a table of 8-byte banks, then
fills `count` 0x14-byte elements after the header: two scaled halfwords chosen by an 8-way jump table (the element
index, plus 4 under a global flag), two or three floats from a `f32[3]` array (scaled by 16.0f unless a flag bit is
set) and a word from an optional pointer. The target has an 8-byte frame it never stores to, hoists the jump-table
base and 16.0f into `$t5`/`$f2` before the loop, keeps `$t0 = arg0` and `$t2 = arg2` (set after those hoisted
constants) with every element access a fixed offset from them (`sh $v0, 0x14($t0)`, `lwc1 $f0, 4($t2)`), reads the
header flags and the `arg2 != NULL` test from `$a0`/`$a2` in the loop, and reloads the global flag every pass.

m2c's draft (the saved best, 2430) was its guarded goto loop:

```c
if (var_a1 > 0) {
    var_t0 = arg0;
    var_t2 = arg2;
    loop_goto_1:
    {
        ... M2C_FIELD(var_t0, s16 *, 0x14) = ...; M2C_FIELD(var_t0, f32 *, 8) = M2C_FIELD(var_t2, f32 *, 0) * 16.0f; ...
        var_t0 += 0x14;
        var_t3 += 1;
        var_t2 += 0xC;
    }
    if ((s32) var_t3 < var_a1) { goto loop_goto_1; }
}
```

The source change, and the measured result before and after (scores, the judge used):

A clean rewrite from the target, then reduced to single reverts (standalone `fast_judge`, the match confirmed with
`compile_and_diff`, 2430 -> 0):

- The loop as a pre-test `for (i = 0; i < n; i++)` that indexes the parameters, `*(s16 *)((u8 *)arg0 + i * 0x14 +
  0x14)` and `arg2[i * 3 + 1]` (or m2c's `M2C_FIELD(arg0, s16 *, 0x14 + i * 0x14)`: also 0). loop.c strength-reduces
  the index forms into the one giv per parameter the target has, and puts its initialisation after the hoisted
  invariants. Back to stepped cursors (`e = arg0; ... e += 0x14;`) in the same `for`: 3470.
- The same indexing as `i = 0; if (n > 0) do { } while (i < n);`: 212, the 8-byte frame gone (only the pre-test `for`
  keeps it).
- Raw offsets, not record members: `arg0->e[i].w` is 425, because a store to a structure member is not taken to
  alias a scalar `s8` global and the flag's load is hoisted out of the loop; the target reloads it.
- `if (n == 0) { n = p->count; } else { p->count = n; }` (the target's `bnel $a1, $zero; sh` then `lh`): the other
  arm order 300. The count parameter as `s32` (no extension before `blez`/`slt`): `s16` 1050. The bank index's sign
  test as `(s16) id >= 0` (`bltz`): `!(id & 0x8000)` 314.

Through the library: prove_chain from the saved best (`--families all --max-judged 0`, the app's pinned 0.6.716) goes
2430 -> 1075 in eight steps and stops with the goto loop untouched. Rewriting only the loop as above (1075 -> 644),
the pinned library then finishes alone: `split_scalar_lifetime` 419, `hoisted_invariant_inline` 304,
`branch_orientation` 4, and decomp-repair main's `search_frame_pad_drop` (v0.6.1129, not yet pinned) drops the
search's `u8 __repair_frame[8]` for 0. The loop step is on the repair list (1797940205-7de0, beside 1797906949-bdf3
and 1797880737-2d24, which ask for the do/while form).

Failed experiments that would otherwise be repeated:

- Typed records and a stepped element pointer under the project profile: 4045 (three reduced address givs, the
  global flag hoisted).
- Stepped byte cursors under `-fno-strength-reduce` (isolated `fast_judge --flags`): 570, then 120 with the first
  `if`'s arms turned, the two parameter copies placed before the `blez` instead of after the hoisted constants. The
  index form needs no profile change.
- 104 cursor/loop/index modules of decomp-repair 0.6.1141 offer no child on m2c's goto loop or on the `for` with
  stepped cursors.

What is controlled evidence and what is one function:

One function. That the parameter copies after the hoisted invariants are loop.c's reduced-giv initialisations (so the
source indexed by the counter) is read from where loop.c inserts them, not checked in the compiler source; the frame
difference between the pre-test `for` and the guarded do/while matches the skill's "each pre-test `for` loop keeps 8
extra frame bytes" hypothesis.
