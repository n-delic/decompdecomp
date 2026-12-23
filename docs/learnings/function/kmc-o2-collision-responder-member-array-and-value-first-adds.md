---
title: A KMC GCC collision responder from m2c's draft: value-first adds, a chained zero, and a parameter-indexed Vec3 member array
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 650-instruction N64 collision responder, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, frame 0x148. It looks up a
quad-tree node, expands a run table into a `u16[36]` frame array, and for each track segment either pushes the object out
of a box (type 4, then leaves the loop) or probes the segment and applies a push and a damped velocity change, with a
six-case `switch` on the segment type (jump table, case bodies in the order 4, 5, 6, 7, 9, 8). The saved best was m2c's
draft at 17204 after 97 attempts.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge`, then `compile_and_diff`).

1. Written typed from the target with the matched sibling's frame habits (it shares the file and two globals): `u16
   sp20[36]`, `f32 sp68[3]` .. `f32 spA8[10]` (a matrix the callees fill, its second row at `spA8[3]`), `s16`, `f32`,
   `u16` out-slots, callees declared as the caller's file declares them (`s16` returns tested with `sll 16`), the pool
   doubles as literals (`0.25`, `0.6`, `0.707`, and `0.3f` promoted in `cond ? 0.6 : 0.3f`), the type-4 hit ending in
   `break`, and the switch's shared tail reached by `goto common` from each case (cross-jumping merges the identical
   `sh`): 17204 -> 9426, frame right at once.
2. Every `field += v;` written `field = v + field;` (the target's `add.s` has the vector element first; one site,
   `F(0x124) += sp88[2]`, stays `+=`): 9426 -> 2525.
3. `sp88[1] = sp98[1] = 0.0f;` for two separate zero stores: the target stores the loop-hoisted `0.0f` register
   (`swc1 $f22`) where two statements give `sw $zero` (985; from the final source, undoing it alone gives 400).
4. One float temporary per block instead of one shared `f`: 985 -> 875 (110 alone from the final source).
5. The library: `reload_temp_inline` (the type's reads written inline, `(*tri & 0xF) == 5 || ...`) and
   `const_read_local_pointer` (`const u16 *tri`): 875 -> 435 -> 5. Without the `const` it is 435.
6. The last row, a loop-hoisted `addu $s0, $s1, $v0` (base first) where every byte-sum spelling gives `addu $s0, $v0,
   $s1`: the parameter-indexed `Vec3` array written as a record's member array, `((Obj *) arg0)->vel[arg4].x`: 5 -> 0.
   An array member's address is the base plus the offset (expand_expr on a COMPONENT_REF of `*arg0`); a cast pointer
   sum puts the index first.

The library now does step 6 (decomp-repair `stride8_float_record_element`, extended to `*(f32 *) (p + C + i * 0xC)` and
`(p + (C + i * 0xC))`, #4864) and step 2 for cast-deref lvalues (`add_assign_operand_order`, #4869: one child per site,
each a step down). Steps 3 and 4 were already there (`constant_store_chain`, `local_web_split`).

Failed experiments that would otherwise be repeated:

- For the base-first `addu`: `*(f32 *) (arg0 + arg4 * 0xC + C)`, `((arg0 + C) + arg4 * 0xC)`, `(arg4 * 0xC + arg0 + C)`,
  `&arg0[arg4 * 0xC] + C`, `((f32 (*)[3]) (arg0 + 0xB8))[arg4][k]`, `((Vec3 *) (arg0 + 0xB8))[arg4].x` and
  `(*(Vec3 *) (arg0 + 0xB8 + arg4 * 0xC)).x` all give index first (5). A record of `u8 e[1][0xC]` read through an
  `(f32 *)` cast also gives 5; `f32 e[1][3]` or a `struct { f32 v, w, x; } e[1]` member gives 0.
- Statement order around `spD4 = 5.0f` and nesting the type-4 test as two `if`s changed nothing (875).
- With a `type` local, grouping `(type == 7 || type == 9)` and a `u16` type mattered (2525 -> 1385); once the reads are
  inline, the grouping makes no difference.

What is controlled evidence and what is one function:

Each step's score was measured alone and from the final source (undoing it alone). The member-array addressing and the
value-first adds are one function; the rule runs were checked on this function's before and after sources only.
