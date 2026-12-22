---
title: A guarded lockstep pointer copy with a cached bound is an index loop that reads the global bound in its test (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 menu routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that removes entry `i` from a
halfword list: it decrements the count and the cursor globals, then shifts the rest of the list down one place and
calls a one-argument helper. The saved best (175) had m2c's loop:

```c
n = (s16)COUNT;
if (i < n) {
    d = (u16 *)(LIST + i * 2);
    s = (u16 *)(LIST + 2 + i * 2);
    do { *d++ = *s++; i++; } while (i < n);
}
```

The only row left in the target was `addu $a2, $v1, $zero` in the delay slot of the loop guard's `beqz`. The bound is
loaded into `$v1` for the entry test and copied into `$a2` for the loop. With the bound in a local, ours loads it into
`$a2` directly and has no copy.

The source change, and the measured result before and after (scores, the judge used):

```c
for (; i < (s16)COUNT; i++) {
    ((u16 *)LIST)[i] = ((u16 *)LIST)[i + 1];
}
```

0 in `fast_judge.py`, and the app recorded the function as matched with it. The global read in the loop test is what
gives the copy: the copied entry test loads it, and loop.c hoists the loop's own read of it out of the loop. That read
becomes a register copy of the entry test's value (hypothesis: cse2 sees the hoisted load equal to the entry test's
register; not traced in the dumps). The guarded `do/while` with `(s16)COUNT` in the guard and in the test is also 0.
The `(s16)` cast must stay: the global is declared `u16`, and bare it is read with `lhu` where the target has `lh`
(200).

The saved best also passed a stray second argument, `getPakFreeBlocks(menuCursorIndex, q)`. m2c added it because
`$a1` still holds the copy's destination cursor at the `jal`, and the search kept `q = d;` inside the loop to give it a
value. The callee's matched C takes one argument (signatures.py reports it), so the argument and its local go.

Failed experiments that would otherwise be repeated:

| state | score |
|---|---|
| saved best | 175 |
| stray argument and `q` dropped, pointer walk and cached `n` kept | 175 |
| index form, bound still cached in `n` | 175 |
| pointer walk with the bound global in the guard and the test | 440 |
| index form with the bound global in the test | 0 |

Each half is no better alone, so a greedy chain cannot find the match. decomp-repair #4099 adds
`guarded_copy_walk_index_for`, which writes both halves as one child (175 -> 0), and extends `inline_global_loop_bound`
to accept the cast and m2c's guarded `do/while` (index form 175 -> 0). Dropping the stray argument is on the repair
list (1797905024-1077), because it needs the callee's matched C.

What is controlled evidence and what is one function:

One function. The scores come from the app's judge. The compiler explanation (the hoisted read becoming a copy) is a
hypothesis, not checked against the cse/loop dumps.
