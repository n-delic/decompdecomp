---
title: A selected float bound clamped per arm, and one float scratch local for three disjoint lives (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
families: selected_bound_clamp_per_arm, ternary_constant_store_if_else, float_select_literal_operand_ternary, sqrtf_nan_check_load_first
---

What the function (or case) looked like and the exact compiler and flags:

A 776-instruction N64 racing camera update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile). It
picks a camera mode with a `switch`, blends the camera position towards a target over a time `dt`, and in the default arm
computes a cos² term between two headings, two inlined `sqrtf` lengths (`sqrt.s`, `c.eq.s`, `bc1t` over the library call)
and a speed scale clamped to a limit chosen by player count. The saved best (32521) was m2c's draft with `M2C_FIELD`
offsets.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge` (the app's judge), each step from the previous one; the app's `compile_and_diff` agreed within 20 at each
submit and recorded the final 0.

1. Written from the target with records (racer, a 0x30 transform, a 0x8B4 state record, two arrays of 12-byte vectors),
   the matched callees' prototypes and the mode test as a `switch`: 32521 -> 8347.
2. The case tree `slti 3; beql (==4); bgtzl DEFAULT; beql (==0); j DEFAULT` is `case 4:`, `case 0:` and `case 1: case 2:
   default:` (nodes 0, [1-2], 4 balance on the range); and case 0's `v[0]` reads after `v[0] = 0.0f` were `0.0f` literals
   (cse used the frame slot holding 0 as the constant's cheapest equivalent, `lwc1 $fs1, 0x10($sp)`, kept across the call):
   6692.
3. `dt = gGameTime - r->time;` written above the first `sqrtf` (the target computes it in the `bc1t` slot, so it lives
   across the fallback call in `$fs0`): 5255 (`sqrtf_nan_check_load_first`, second site).
4. `extern volatile f32` for the two timers the symbol table types as volatile: 4825.
5. `-dist` written inline in each arm of `if (dt > 1.0f)` (each arm its own pseudo) and the else arm's length its own local:
   4015, 3815.
6. The cos² block's squared lengths as locals in the order `a; b; off = G[i]; t[1] = ...; dot = ...;` (grid of 120
   orders): 1755.
7. `r->mode = (playerCount == 1) ? 1 : 2;` as `if (..) { r->mode = 1; } else { r->mode = 2; }`: 1445
   (`ternary_constant_store_if_else`).
8. `k = 0.4f; if (playerCount >= 2) { k = 0.1f; } dist -= drop * k;` as `dist -= drop * ((playerCount >= 2) ? 0.1f : 0.4f);`:
   870 (`float_select_literal_operand_ternary`, which wrote `dist - = ...` for the compound assignment until #5025). CSE then
   loses `t[1]` at the conditional's join and reloads it from the frame, as the target does.
9. One float scratch local `a` for the denominator `a = (x0*x0 + x2*x2) * (r0*r0 + r2*r2)` and for both arms' `sqrtf`
   lengths: 240. The merged pseudo is global and conflicts with `$f0..$f8` in the cos² block, so global.c gives it `$f10`
   and both `sqrt.s` compute straight into it (no `mov.s` after the fallback join).
10. `lim = 1.1f; if (playerCount >= 2) { lim = 0.99f; } if (dt > lim) { dt = lim; }` as `if (playerCount >= 2) { if (dt >
    0.99f) { dt = 0.99f; } } else if (dt > 1.1f) { dt = 1.1f; }`: 0 (`selected_bound_clamp_per_arm`).

Why step 10 (sched.c, read in the compiler's source): `adjust_priority` gives the launch priority to a `birthing_insn_p`
insn, one whose destination is set exactly once. With `lim` (set twice) the condition's `slt` is the birthing insn and goes
next to the branch, the 1.1 load is scheduled before the sum that feeds `dt`, `lim` overlaps the product and takes `$f4`,
and the sum moves into the branch slot. Per arm, each literal is its own once-set register: its load goes right before the
branch, after the sum, both reuse `$f0`, the slot stays a `nop`, and jump2 cross-jumps the two identical
`c.lt.s; bc1tl; mov.s` tails into the one compare the target shows.

Failed experiments that would otherwise be repeated:

- The `lim` selection as a ternary, as `if`/`else` either way round, `lim < dt`, `0.88f + ...`: 240, identical code (grid,
  16 spellings). `lim` set before the `vec3Length` call: 2810. The clamp per arm with the `else` arm's literal first
  (`if (playerCount < 2)`): 240.
- `k` as `if`/`else` or a ternary into `k`: no change (1445); only the conditional written in the operand moved it.
- The product's spelling (`dot * (dot / d)`, `(dot / d) * dot`, `dot / d * dot`) and the order of the three statements after
  it: identical code (grid, 18 spellings).
- Merging the scratch lives in pairs instead of all three: `len`+`f` 1070, `a`+`len` 1080, `a`+`f` 885, all three with `a`
  the first squared length rather than the denominator 1085.

What is controlled evidence and what is one function:

Steps 7, 8 and 10 are controlled: one edit each from the same source, judged alone, and the library rules reproduce them
(the rule's child for step 10 is byte for byte the matching source). The scheduling explanation for step 10 is read from
`sched.c` and the `-dsched` dump of this function (`;; ready list at T-2: 1032 (9) 1035 (1) 1042 (7f000001)`); the
register explanation of step 9 is one function's allocation (explain_regs.py).
