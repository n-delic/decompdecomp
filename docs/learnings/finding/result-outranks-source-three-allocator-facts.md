---
title: result outranks source three allocator facts
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

The loader of `default-hoist-before-branch-forces-conflict.md`, continued from its 170 (a 319-instruction N64
function, SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`). A pointer fix-up written as a statement macro
and used in four blocks, two per loop:

```c
{ s32 base; Obj *obj; s32 off; s32 fld; s32 res;
  off = rec->data; base = (s32)D; off = off + base; rec->data = off; obj = (Obj *)off;
  fld = obj->field; res = fld + base;
  if (fld < 0) { res = ~fld; obj->field = res; } else { obj->field = res; }
  ... }
```

The target keeps `fld` in `$v1`, `res` in `$v0` and `base` in `$a0`; the 170 source gave `fld $v0`, `res $v1`,
`base $v1` in all four blocks (32 register rows), and two `move`s after a table loop's entry test in the wrong order
(2 rows).

The source change, and the measured result before and after (scores, the judge used):

1. 170 -> 160: the table loop's counter set before its guard, `i = 0; if (t->count >= 0) { ... for (; i <= t->count; i++) }`
   instead of `i = 0;` as the guarded block's first statement after its declarations. The `bltz` delay slot then takes
   `move $a2,$zero` from above the branch, as the target has it. (`m = ptr; i = 0;` in the block: no change; the
   guard dropped for a plain `for (i = 0; ...)`: 985.)
2. 160 -> 0, three edits that are each 160 alone and in any pair:
   - `base` declared once at the top of the function (the four blocks only assign it). A block-local pseudo is
     coloured by local-alloc, which runs before global.c, so `base` took `$v1` first and `fld` (which conflicts with
     it) could not have it. Referenced in four blocks it is a global pseudo, allocated after `fld` and `res`: `$a0`.
   - `s32 res;` declared before `s32 fld;`. global.c sorts by `floor_log2(refs) * refs / live` in integer division
     and breaks a tie by pseudo number, which follows declaration order here (the dumps number the block's
     locals 301-305 in declaration order).
   - each `obj->field = res;` wrapped in `do { } while (0);`: one deep in the first loop, two deep in the second
     (whose body sat in two fences already). `res` lives one insn longer than `fld` (5 against 4: both arm stores
     count), so with equal references it ranked 12 against 16; the fences add loop-depth weight to `res`'s
     references only, and from 20 references it ties `fld` at 16 and wins on number. Depths (1,2), (2,2), (1,3),
     (2,3) all gave 0; (1,1) 150.

decomp-repair `result_outranks_source` writes the three as one child (depths 1-3, with and without the
function-scope operand), after writing out a statement macro, and `statement_macro_expand` now replaces a macro
parameter used as a member name (`obj->field`): it left `field` unreplaced, so the expanded child never compiled and
every family that needs the macro written out had nothing to read. `guard_counter_init_hoist` now also takes a
reset that follows the guarded block's leading declarations (step 1). From the saved 170, those two library children
in a row reach 0: `guard_counter_init_hoist` 160, then `result_outranks_source` 0 (depths 2 and 3; depth 1 is 150).

Failed experiments that would otherwise be repeated:

- Making each of `base`, `obj`, `off`, `fld`, `res` function-scope (all 31 subsets), without the reorder and the
  fences: 160 at best; `off` function-scope 520-960.
- The fences at the same depth in both loops, one deep: 150.

What is controlled evidence and what is one function:

One function, four instances. The allocation order and priorities come from `passes.py` dumps (`-dl -dg`); the
scores are the app's judge (`fast_judge.py`, confirmed by the app's `compile_and_diff`: matched).
