---
title: A library strncmp: the guard as an early return and the parameter as the counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's `strncmp` (25 instructions), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile. The target opens `bnel $a2, $zero, L; addiu $a2, $a2, -1; j end; move $v0, $zero`, compares against a
hoisted `-1`, tests three exits that each `bnel`/`beql` to the epilogue with `subu $v0, $v1, $v0` in the slot, and
reloads both bytes only on the loop's normal exit. The saved best was the autopilot's m2c draft at 635: a phantom
`f32` third parameter (the callers pass three arguments), the counter in a copy `var_a2 = arg2 - 1` set above the
guard, a single-exit `ret = ...; goto done;` form, and a join block whose loads the break paths skip, so the tail
read `var_v1` uninitialised.

The source change, and the measured result before and after (scores, the judge used):

Exact (the app's judge, recorded matched):

    s32 strncmp(u8 *arg0, u8 *arg1, s32 arg2) {
        ...
        if (arg2 == 0) { return 0; }
        arg2--;
        while (arg2 != -1) {
            if (*var_a0 != *var_a1) break;
            if (arg2 == 0) break;
            if (*var_a0 == 0) break;
            var_a0 += 1; arg2 -= 1; var_a1 += 1;
        }
        return *var_a0 - *var_a1;
    }

Edits measured with fast_judge on the m2c draft written with plain returns and the signature fixed (940):

| state | alone | with the early return |
|---|---|---|
| draft | 940 | 565 |
| the tail reads `*p - *q` (join block's loads dropped) | 905 | 245 |
| the parameter is the counter, `arg2--` inside the guard | 920 | 340 |
| both | 880 | 20 |

then the pointer step before the counter's (`allocation_lever`) gives 0. The early return is decomp-repair rule
`tail_guard_literal_early_return` (#4204); the other two are on the repair list (counter copy to parameter, join
block loads to a tail read).

Failed experiments that would otherwise be repeated:

- `while (n-- != 0 && *s1 == *s2) { if (n == 0 || *s1 == 0) break; ... }` (newlib's): the `&&` in the loop test stops
  the loop's rotation (no bottom `bne $a2, $a3`), far worse.
- One `||` test (`if (*s1 != *s2 || n == 0 || *s1 == 0)`): 1145-1840, `sltu`/`or` arithmetic instead of three branches.
- Separate tests that `return *s1 - *s2;` each: 520. cse knows `*s1 == *s2` after the first test and folds the second
  exit to `move $v0, $zero` and the third to the loaded zero; with `break` to one tail the exits share the `subu`.
- u8 locals and a `goto out` label: 2185-3075 (the inner `n == 0` exit merged with the loop test).
- A separate counter local `v = n - 1` with everything else exact: 1705; the parameter itself: 0.

What is controlled evidence and what is one function:

One function. The cse folding of a returned difference after an equality test, and the loop rotation lost to an `&&`
loop test, are GCC 2.7.2 behaviour seen here, not traced in the compiler's dumps.
