---
title: A float clamp's m2c temporary named for the consumed variable's register is that variable written back (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 102-instruction N64 float update on a record (a ratio advanced by a step, flag bits set when it passes a limit, the
result clamped to `[0, limit]`), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (its own profile, unchanged). One arm
reflects the value about the limit and clamps it at zero; m2c held the reflected value in a temporary named for the
same saved register as the variable it was computed from:

```c
temp_fs0 = arg2 - (var_fs0 - arg2);
if (temp_fs0 < 0.0f) {
    var_fs0 = 0.0f;
    goto block_21;              /* block_21: return var_fs0; */
}
return temp_fs0;
```

The tell in the target: `sub.s $f20, $f22, $f0` (the result in var_fs0's own `$f20`), then `bc1tl .L; mov.s $f20, $f0`
(the zero written into the same register in the likely slot) and `j end; mov.s $f0, $f20`. Ours put the temporary in
`$f2`, used `bc1t` and returned `mov.s $f0, $f2`: three register rows and one opcode row (215).

The source change, and the measured result before and after (scores, the judge used):

The temporary written back into the variable it consumed, at its three sites:

```c
var_fs0 = arg2 - (var_fs0 - arg2);
if (var_fs0 < 0.0f) {
    var_fs0 = 0.0f;
    goto block_21;
}
return var_fs0;
```

215 -> 0 (fast_judge, confirmed by the app's compile_and_diff). One pseudo for both values lets the zero store become a
`mov.s` into the same register, which reorg puts in a `bc1tl` likely slot; two pseudos leave the clamp a plain `bc1t`.

Failed experiments that would otherwise be repeated:

An earlier agent tried the compare against a literal instead of the saved best's `limit` fence (220) and writing the
zero into the temporary instead (230): both keep two pseudos. The fence is irrelevant: with or without it the
write-back is exact. decomp-repair `consumed_value_reuse` is this rewrite but returns nothing for a function that has
any `goto`, and skips a site whose consumed local is written again in the block (repair request 1797906955-0c91,
sibling of 1797898566-2f6a for loops).

What is controlled evidence and what is one function:

One function. The general reading (an m2c `temp_X` beside a `var_X` of the same register, computed from it at its last
read, is the game's variable updated in place) agrees with 1797898566-2f6a's cursor case in the same game.
