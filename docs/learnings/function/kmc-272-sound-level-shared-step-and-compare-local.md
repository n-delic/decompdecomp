---
title: KMC GCC 2.7.2: a reused step keeps one interpolation unfolded, a reused compare local moves the slt tie
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 per-player sound-level update of 531 instructions, built with KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It
sets five flags from two `u16` state fields and updates a mask word. Then, for each of four channels, it takes a speed
from wheel floats (`abs.s`, float to `u32`, kept as `u16`), finds the segment of a five-point breakpoint table, and
interpolates two values with integer divisions. It stores them to a sound slot and sets threshold bits from two `s16`
limits. The saved best was m2c's draft at 16666, with a frame 8 bytes short and `$s7` missing.

The source change, and the measured result before and after (scores, the judge used):

Scores are from the app's judge (`fast_judge.py`, then `compile_and_diff`).
- A typed rewrite from the target scored 7615 at the first compile, with the frame and saved registers right: records
  for the racer state (wheels of 0x5C bytes at 0x488), the curve table (0x28 bytes) and the sound slots.
- `extern const` on the two bit tables the loop only reads let their loads move above the slot's zero stores. Moving the
  slot pointer before the state pointer, flipping the flag tests' operand order and giving the fade arm its own pointer
  took it to 6690.
- Computing both interpolations into locals before either store, with `hi = b0 + step * (i + 1)`: 1768.
- **One `step` variable for both curves, reassigned for the second before the first interpolation is written**
  (`step = ..b..; lo = ..; hi = lo + step; step = ..a..; lo2 = ..; hi2 = lo2 + step;`): 695. The target keeps
  `addu a0, t3, t0; subu a0, a0, t3` for the first `hi - lo` and folds the second to `step`. combine folds
  `(lo + step) - lo` through simplify_plus_minus only when it can substitute `hi`'s set into the minus. `can_combine_p`
  refuses that when a register the source uses is set in between (`use_crosses_set_p`), which the reassigned `step` is.
- `wheels = state->wheels;` below the early `return` (the library's `exit_guard_assignment_sink`): 275.
- The first flag test as `(skid | air | stop | pit)`, not `||`: 70. fold_truthop only merges two plain comparisons into a
  non-short-circuit OR, so a `||` chain of four always keeps a branch between its pairs. The target has one `or` chain.
- `slots[j].x` subscripts in place of a slot pointer local (the library's `element_pointer_web_index`): 60.
- **The four limit tests read through one `s32` local**, `limit = curve->lim0; if (limit < slots[j].a)`: 0.
  gen_int_relational always emits `(lt lim a)`. local-alloc ties the `slt` result to operand 1 when that operand is a
  block-local pseudo that dies there. One local assigned in four blocks "dies more than once", so local-alloc gives up on
  it and the result ties to operand 2. That gives `lh $v1, lim; lh $v0, a; slt $v0, $v1, $v0`, the target's registers.

decomp-repair #4876 (rules `logical_or_flag_chain_bitwise` and `compare_member_shared_lhs_local`) proposes the last two
hand steps. The step reuse is on the repair list.

Failed experiments that would otherwise be repeated:

- Seven spellings of `hi` for the first interpolation (`lo + step`, `step + lo`, `hi = lo; hi += step`,
  `b0 + step * i + step`, `b0 + (i + 1) * step`, ...), each with the stores inline or through locals, scored 1778-6705.
  Only reusing `step` keeps the `addu; subu` pair.
- `const` on the curve table changed nothing. Without `const` on the bit tables the final source scores 185. Writing
  the interpolations straight into the stores scores 1595.
- Flag types (`u8`, `s16`, `s32`) and `||` groupings of the first test compile identically. Only `|` merges them.
- For the limit tests: direction (`a > lim`), casts, `!(a <= lim)`, store-flag forms (`(a > lim) & 1`, `!= 0`), reading
  through `&D_800D6530[j]` and a row-pointer type for the slots all gave 60 or worse. An `s16` limit local gave 60.
- No library child improved 60 in an uncapped `prove_chain --families all` (1979 children).

What is controlled evidence and what is one function:

Both compiler mechanisms are read from GCC 2.7.2's own source (combine.c `can_combine_p`, cse.c `simplify_plus_minus`,
fold-const.c `fold_truthop`, local-alloc.c `combine_regs`, mips.c `gen_int_relational`) and each was confirmed by one
edit on this function. The sources stayed the same otherwise. They have not been tested on a second function.
