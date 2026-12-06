---
title: aero fighters source repair batch
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-06
---

Functions: small N64 functions (IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul) of one game, each matched by hand
and then reproduced by a decomp-repair family judged with fast_judge on the project (isolated scores, not controlled
regressions):

- comma_assign_else_arm: `if (A || (v = K1, B)) { v = K2; }` -> `if (A || B) { v = K2; } else { v = K1; }`: 471 -> 371 on the
  m2c draft (the 100 points the hand match gained; the rest was folding two temporaries).
- switch_u8_selector_mask: `switch (<mask chain on a u8 parameter>)` -> `switch (arg & 0xFF)`: 15 -> 0 (lb became lbu).
- param_in_scaffold_drop + home_pointer_narrow_param + indirect_call_argument_fit: two vtable thunks, 14 -> 0 each. The
  scaffolding alone scores worse (105); the dropped or swapped second argument of the table call is what makes it exact.
- passthrough_param_gap: `f(s32 arg0, u16 *arg2)` -> `f(s32 arg0, s32 arg1, u16 *arg2)` with the callee's prototype and call
  gaining the pass-through argument: 15 -> 0.
- stack_unk_local_buffer: a four-byte `M2C_UNK sp58` whose address goes to calls -> `f64 sp58[6]`, room from the next spYY: 38 -> 33.
- symbol_value_via_declared_base: a mid-struct global written as its declared neighbour plus offset: 465 -> 20 (table
  pointer) and 760 -> 50 (a u16 flag field).
- pointer_integer_compare_cast: both sides of an integer/pointer comparison cast to s32: part of 275 -> 5.

Failed: narrowing an `int *__repair_homeN = &argN` parameter to u8/s16 alone raised a twin pair's score (23 -> 135-144 under ido-7.1;
the hand match also folded the `temp2`/`temp` copies and used ido-5.3). The twin look-alike path missed three twins of one
constructor because its literal search edited one occurrence of a repeated value (`2.0f` written twice shares one `lui`):
fixed in lookalike_profiles by changing a repeated value everywhere at once.

Evidence: one function per family except the vtable thunks (two) and the symbol family (two).
