---
title: braces in a loop body spend insn UIDs that decide whether a later subexpression is hoisted (-O1)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001-as0004) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags: a 173-instruction N64 vertex-shading loop
(two nested `do`/`while` over a 57 x 49 grid: normalise a byte vector, dot it with a light, scale three colour
coefficients, clamp each to 0xFF, store three bytes at `row * 3 + j * 0xAB`). The saved best was 725 under the project
profile; the brief's "closer attempt" was 20 under `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`
(applied with a `compiler_experiments` trial and `suggest`).

The source change, and the measured result before and after (scores, the judge used, fast_judge with that toolchain):
1. 20: the red clamp's local took `$a1`, the target's `$a0`. The 2nd and 3rd `trunc.w.s` (`fix_truncsfsi2`) clobber a
   scratch that local-alloc gives the first free register, `$a0`, and `red` lived across them (greg: 128 conflicts with
   hard reg 4). Fix: copy before the clamp, `red2 = red; if ((s16)tmp0 >= 0x100) { red2 = 0xFF; } rgb[0] = red2;` so
   `red` is block-local and `red2` is born after the conversions -> the register rows went, but 475: loop.c stopped
   hoisting the second `row * 3`.
2. Cause: at -O1 (no `-fexpensive-optimizations`) `expand_expr` drops subtargets while `preserve_subexpressions_p()`,
   i.e. `INSN_UID (last insn) - INSN_UID (loop start label) < n_non_fixed_regs * 3`. The copy's insns pushed
   `idx_2 = (row * 3) + j * 0xAB` past the limit, so `row * 3` was built in `idx_2` itself (loop: "savings 1 not
   desirable") instead of its own temporary (two insns, "moved", hoisted to `$s1`).
3. Writing the one-statement `if` bodies without braces (`if (t < zero) t = zero;`) gives back the UIDs the braces'
   binding notes took: 475 -> 0. Hoisting the block-scope declarations to the top plus one unbraced `if` also gives 0;
   either alone does not.

decomp-repair: `clamp_copy_locals` now reads a clamp tested on another value and offers it with every one-statement
`if` unbraced as one child; `if_body_unbrace` is a new family (decomp-repair PR #2757). From the score-20 source,
`decomprepair run clamp_copy_locals` gives an exact child.

Failed experiments that would otherwise be repeated: retyping `red`/`tmp0` (s16, u16, s32, int, u8: 20 or worse);
moving the declarations; `rgb[0] = red = tmp0`; a ternary or `if/else` for the clamp (845-895); `idx_2 = base + ...`
(461) or `j * 0xAB + row * 3` (65: hoisted but the add's operand order differs); prove_chain over all families (400
children, none below 20).

What is controlled evidence and what is one function: one function, but the rule is GCC 2.7.2's own code
(`stmt.c` `preserve_subexpressions_p`, `local-alloc.c` `alloc_qty_for_scratch`); any long -O1 loop body near the UID
limit can flip a hoist on a brace, a declaration or a one-line copy.
