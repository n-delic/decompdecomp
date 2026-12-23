---
title: KMC GCC settings-menu rows, a constant argument local seen only past a join, and a saved u8 result as s32
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 674-instruction N64 settings-menu drawer, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: it saves the active
entry index (`prev = f(2)`), draws up to ten rows with a five-argument row drawer (the fifth argument at `0x10($sp)`),
in an `if (A && B) { .. } else { .. }` and an `else if` page, and restores the index (`f(prev)`); two other pages
draw a list in loops.

Judged with the app's judge (`fast_judge`, confirmed exact by `compile_and_diff`):

- m2c's draft: 16306. GCC cross-jumped identical row calls (both arms set the arguments and the stack word, then `j`
  to one `jal`); m2c's draft of the shared call has four arguments, the stack word dropped, and a loop increment from a
  `jal`'s delay slot placed before the second read of the same element (`[i + 1]`, wrong C).
- Written from the target, each arm's call with its fifth argument, tables typed `s32 T[][K]` from their strides: 2740.
- The library from there: `arm_private_rename` (one saved result per block, `$s4`/`$s5`) 2165, then
  `literal_init_into_for_header` (`for (i = 0, y = 0x73; ...)`) 2105.
- The row drawer's literal first argument `0xA0` as one local `x = 0xA0;` passed by every call: 2105 -> 400. The
  target sets `addiu $s3, $zero, 0xa0` once and uses `move $a0, $s3` only in the arm reached by two jumps and after the
  join; every other call has the literal. cse substitutes the known constant along each extended basic block and
  loses it where two paths meet, so there the saved register is read (hypothesis from cse's scope; the effect is
  measured).
- Placement of that assignment: inside the block, after `prev = f(2);` or just before the first call: 0 (with the next
  step). As the declaration's initialiser at function entry, `s32 x = 0xA0;`: 100.
- The saved result: the callee's matched definition is `u8 f(u8)`; ours masks (`andi $a0, $s4, 0xff`) before the
  restoring call, the target only moves. `s32 f(s32);` in this unit and both saved locals `s32`: 400 -> 0.

Failed experiments that would otherwise be repeated:

- Return type alone `s32 f(u8)`, parameter alone `u8 f(s32)`, locals alone `s32`, return and locals, parameter and
  locals, `s32 f(s32)` with `u8` locals: all 400 (the same instructions). Only all three together are exact.
- An unprototyped `u8 f();` with `u8` locals: 460, no change.
- Library families on the 400 source (`callee_return_wide`, `narrow_widening`, `call_argument_width_*`,
  `byte_local_widened_masked_assign`, `array_index_width`): no child improves. On 2105,
  `integer_argument_early_local`, `loop_call_literal_local`, `sentinel_constant_local`, `constant_condition_local`:
  none improves.

What is controlled evidence and what is one function:

The single-edit and combined scores above are controlled (one source each, one judge). That a constant argument kept
in a saved register only after a join means a local, and that a saved narrow result handed back unmasked means a word
prototype, is one function. Repair requests 1797998276-e427, 1797998276-c123 and 1797998276-c501 ask for the three
steps the library lacks.
