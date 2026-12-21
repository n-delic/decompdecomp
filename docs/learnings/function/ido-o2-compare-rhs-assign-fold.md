---
title: IDO -O2: if/else tail-return duplication and RHS assignment fold in equality compare
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

A 37-instruction N64 lookup function checks an object's primary ID field against a 24-bit masked key, and if it does
not match, scans two fixed-length ID arrays (5 and 3 entries), recording the full ID in a result field and returning
a `u8` found flag. The saved m2c goto-loop candidate scored 645 under `ido-7.1 -O2`.

Two source-shape observations closed the function to an exact match (645 -> 0) under the function's existing
`ido-7.1 -O2` profile:

1. **Structured `if`/`else` with a single `return isFound;` at the end (765 -> 5):** Writing the initial check as an
   early `return isFound;` after `isFound = 1;` let IDO constant-fold the return to `addiu $v0, $zero, 1` instead of
   `addiu $v1, $zero, 1; ... jr $ra; andi $v0, $v1, 0xff`, and prevented tail-duplication of `return isFound;` into the
   second loop's `break` block. Wrapping the two `for` loops in the `else` arm with a single `return isFound;` at the
   end matched all 37 instructions except one operand-order swap (`bne $v0, $t6` vs target `bne $t6, $v0`, score 5).

2. **Folding the local initialization into the `==` RHS (5 -> 0):** With `s32 key = arg1 & 0xFFFFFF;` before the `if`,
   both `if (obj->id == key)` and `if (key == obj->id)` compiled to `bne $v0, $t6` (score 5), as did inlining
   `(arg1 & 0xFFFFFF)` at every use (score 5). Staging `obj->id` in a local scored 45, and inverting to `!=` scored 440.
   Declaring `s32 key;` and folding its assignment into the RHS of the equality test,
   `if (obj->id == (key = arg1 & 0xFFFFFF))`, emitted `bne $t6, $v0` and matched byte-identically (score 0).

Controlled single-function result verified by the app's linked judge (`score 0`, no scaffolding, no profile change).
The RHS assignment fold (`T v = expr; ... if (lhs == v)` -> `T v; ... if (lhs == (v = expr))`) is a clean,
generalizable rewrite for `decomp-repair` (`compare_rhs_assign_fold`) when IDO canonicalizes compare operand order.
