---
title: a pointer's word stored and then read through again is one load into a local of its own (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 121-instruction sound-chain builder in an N64 racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
function's own profile). Its loop walks a table of record pointers (`u8 **var_s4`), stores each one into a new pool
entry and reads a signed byte through it:

```c
*(u8 **)(temp + 4) = *var_s4;
a1 = *(s8 *)(*var_s4 + 1);
var_s4++;
```

The saved best was 100 with one row: an extra `lw $v0, ($s4)` after `sw $v0, 4($s0)`. GCC cannot prove that the store
through `temp` leaves `*var_s4` alone, so it loads it again; the target loads it once.

The source change, and the measured result before and after (scores, the judge used):

- `v = *var_s4; *(u8 **)(temp + 4) = v; a1 = *(s8 *)(v + 1);`, reusing the function's pointer local `v` (it also holds
  a later call's result): 100 -> 70, register rows only (`$a1` for `$v0`, then the call result in `$a1` for `$a0`). The
  shared local is one pseudo for both values, so the call result's register follows the load's.
- the same with a local of its own (`e`): 70 -> **0** (fast_judge, the app's judge-worker, then the app's
  `compile_and_diff`: matched, linked bytes identical).
- a block-scoped `{ __typeof__(*var_s4) _loaded = *var_s4; ... }` around the two statements: also 0, straight from the
  saved best. decomp-repair `rules/deref_copy_reread_local.json` (#4047) writes that form.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` on the saved best with the pinned library (0.6.716): nothing in the first 400 of 779
  children. `copy_load_hoist` (typed field-cell copies only), `global_read_local`, `second_field_read` and
  `pointer_reload_web_split` give no child on this shape.

What is controlled evidence and what is one function:

One function. The alias rule (a store through an unrelated `u8 *` forces the reload of `*p`) is ordinary GCC behaviour;
that the load's local must not be shared with another value is measured here only.
