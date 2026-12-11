---
title: SN GCC 2.8.1: a copy whose source and destination both stay in use, and cross-section variable reuse
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 714-instruction N64 model loader (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`, the
function's own profile, unchanged). Three sections: format 0 (allocate through a five-way `switch`, then store six
`buffer + offset` pointers through `model`), format 1 (allocate, align a cursor, store three optional sub-pointers),
and an optional skin block (allocate, read records in a loop, remap index triples). The target keeps `buffer` and the
copy `model = buffer` in two registers: every sum is `addu $v0, buffer, off` and every store `sw $v0, X(model)`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (fast_judge with the app's judge-worker, then `setup.py try` for the saved best).
Saved best before: 1290.

- Skin block, first record loop: `for (; i < n; i++, r++)` written as `if (n != 0) do { ... i++, r++; } while (i < n);`
  so combine does not sink `i = 0` into the duplicated exit test: 1370 -> 1085.
- Section counts as block locals, then the first arm's second count and the skin block's fourth count written as one
  function-level `cnt`: 1465 -> 1315 (the target used one `$s` register for both).
- Skin block: `aux += U16(skin, 0) * 4` (read back the stored count instead of `(u16) n0`): 1315 -> 1230; the size of
  the third allocation as `U16(skin, 4) * 2`: -> 785.
- Skin size as `size = 0x1C; size += n0 * 4; size += n0 * 12; size += n1 * 60;`: 785 -> 775.
- `i = 0;` moved from before the skin pointer to after `aux = skin + 0x1C;`: 775 -> 510.
- The copy split (format 0): see below. 510 -> 370.
- `S16(model, 0x3C) = 15;` moved after `S16(model, 0x34) = n3;` and `I32(model, 0x2C) = 0;` just before
  `D_8002D400++`: 370 -> 160 -> 100 (store order only).
- Format 1: the aligned cursor written as the function-level `aux` (it lives into the skin block, so cse keeps the
  aligned value canonical and `start = cursor` stays a plain copy): 100 -> 55; that arm's first count written as the
  function-level `format` (the target reused `format`'s register): 55 -> 1, and 0 when linked by `setup.py try`.

The copy split. With `model = buffer;` anywhere in the same extended basic block as the sums, cse makes `model`
canonical (it lives longer) and rewrites `buffer + off` into `model + off`. A `do { } while (0)` fence stops cse1 and
local-alloc's `optimize_reg_copy_1` (both stop at loop notes), but cse2 runs after loop and ignores loop notes, so it
merges them anyway (seen in the `-da` dumps: cse keeps the sums on `buffer`, cse2 has them on `model`). A label between
the copy and the sums stops cse only if it has two uses when cse2 computes the block's path: cse follows a label with
one use that a barrier precedes, and when cse2 itself folds one of two jumps to the label it reprocesses the block and
then follows it. What worked was a guard whose two jumps only combine can fold:

```c
if (buffer == NULL) { func_80104DE0(stream); return; }
model = buffer;
if (((((u16) n0) >> 16) != 0) && ((((u16) n2) >> 16) != 0)) { D_8002D400++; }
PTR(model, 0x14) = buffer + 0x54;   /* ... the other five sums */
```

Neither cse pass simplifies `(zero_extend x) >> 16`, so both jumps of the `&&` survive to cse2 and their shared label
ends the block; combine then proves each jump always taken (nonzero bits) and turns it into an unconditional jump,
and jump2 after reload deletes the dead guard. The final code has no trace of it. This guard is scaffolding: the
original source probably had a natural shape with the same effect, which was not found.

Failed experiments that would otherwise be repeated:

- Copy before the null test, plain or fenced, or `if ((model = buffer) == NULL)`: 705 (worse).
- `if (buffer != NULL) { model = buffer; } else { fail; return; }`: unchanged; jump1 reorders it so the success label
  has one use after a barrier and cse follows it.
- The copy in each `switch` arm (`buffer = f(); model = buffer;`): sums and stores split as in the target, but cse's
  `(set REG0 REG1)` rule swaps each arm into `model = v0; buffer = model` and cross-jumping merges the copies: 2250.
- A second null test `if (buffer == NULL && model == NULL)` with the copy fenced before it: cse2 folds the second jump,
  reprocesses the block and follows the label: 705.
- A guard of one never-taken jump (`if (buffer == NULL && ((u16) n0 >> 16) == 0)`): combine leaves
  `move $v0, $zero; beqz $v0` because a never-taken jump becomes `(set pc pc)`, which it cannot recognise: 1375. The
  guard has to be one combine makes always taken.
- A guard whose body is only `return;`: jump1 turns `if (!B) goto L; return; L:` into a jump to the return label, so
  the label has one use and cse skips the block: no change.
- Sums computed into locals before the copy: cse keeps them on `buffer`, but sched1 hoists the copy above them (it
  births a register) and `optimize_reg_copy_1` then rewrites them to `model`.

What is controlled evidence and what is one function:

The pass behaviour (cse1 and local-alloc stopping at loop notes, cse2 not, the follow rules for one-use labels, the
reprocessing after a folded jump, combine's handling of always-taken versus never-taken jumps) was read in the GCC
2.8.1 source (`cse.c` `cse_end_of_basic_block`, `cse_basic_block`, `cse_main`; `local-alloc.c`
`optimize_reg_copy_1`; `combine.c`) and confirmed in this function's `-da` dumps. Every score is one function. The
cross-section variable reuse is the `outer_local_reuse` family in decomp-repair.
