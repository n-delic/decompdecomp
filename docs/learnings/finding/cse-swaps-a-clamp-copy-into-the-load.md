---
title: cse swaps a clamp copy into the load
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction save-slot list builder, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. Its tail clamps a halfword
count against a word limit and stores the result: `lh $a0` (count), `lw $a1` (limit), `slt $v0, $a1, $a0`,
`beqz $v0` with `addu $v1, $a0, $zero` (the default copy) in its delay slot, then `addu $v1, $a1, $zero`,
`slt $v0, $a0, $v1`, `bnel` with `addu $v1, $a0, $zero`, and `sh $v1`. Every C spelling of
`r = n; if (lim < n) { r = lim; if (n < r) r = n; }` (and the saved best's global form with a `do { } while (0)` fence
on the inner copy) left four register rows: the count loaded into `$v1` and copied to `$a0`, the result and the count
trading registers.

The rule (cse.c, "Special handling for (set REG0 REG1)"): when `(set r n)` directly follows the insn that sets `n`, and
`r` is its quantity's first register (`make_regs_eqv` makes a new register first when it lives past the basic block and
its last use is later than the current first register's), cse rewrites the pair so the earlier insn sets `r` and the
copy goes back to `n`. A clamp's result outlives the value it clamps (it is stored at the end), so the load always lands
in the result's pseudo, and global.c then gives that pseudo the result's register.

The source change, and the measured result before and after (scores, the judge used):

Compute the compare into a flag before the copy, so an insn sits between the load and the copy and the swap never
fires; reorg then puts the copy in the `beqz` delay slot as the target has it:

    i = D_count; c = D_limit < i; r = i;
    if (c) { r = D_limit; if (i < r) r = i; }
    D_result = r;

20 -> 0 (fast_judge, then the app's `compile_and_diff`: byte-identical). With a fresh local for the count
(`n = D_count; c = D_limit < n; r = n; ...`) it is 0 too. decomp-repair rule `clamp_copy_after_compare_flag`
(PR #4017) writes it from both the local form and the saved best's global form, each child judged 0.

Failed experiments that would otherwise be repeated:

- `r = i;` after the limit's load (`lim = D_limit; r = i; if (lim < i)`): no swap, every register right, but cse then
  compares against `r` (now the first register) and the inner test uses the limit instead of `r`: 410.
- The default copy in an `else` arm (`if (...) { ... } else r = n;`): 485-525, the else arm moves out of line.
- A conditional expression for the whole clamp: 332-425.
- The flag alone on the saved best's global form, the result still the loop counter: 40 and 725.
- `prove_chain.py --families all` on the saved best (371 children) and on the local form (350): nothing below 20.

What is controlled evidence and what is one function:

Controlled: on this function, removing only the flag (the local form) returns the swap and the score 20, and the rule
recovers the exact source from both earlier forms. The cse rule is read from the shipped gcc-2.7.2-kmc source. One
function so far; the same swap should meet any `r = n;` default copy placed right after `n`'s load when `r` lives longer.
