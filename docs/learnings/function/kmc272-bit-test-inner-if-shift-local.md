---
title: A flag test joined to a bit test needs the shifted bit in an inner local (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 39-instruction search over a table of 0x330-byte slots (an N64 game): a counted `for` over an index list returns the
first active slot whose bit is clear in an object's mask. The profile is the matched neighbours' (`-g` added to the
project's flags; without it the exact source scores 160, only the final `jr $ra` moved).

`if ((slot.flags & 1) && !(obj->mask & (1 << idx)))` scores 625: GCC folds the test to `srav; andi 1`, while the target
has `sllv $v1,$t1,$a2; and $v0,$v0,$v1` with the 1 hoisted into a register. Nesting it with the bit in a local is exact:

```c
if (effectSlots[idx].m0 & 1) {
    s32 bit = 1 << idx;
    if (!(obj->mask & bit)) { ... }
}
```

decomp-repair rule `masked_bit_inner_if_local` (#4778) offers it. The saved m2c `goto` loop scored 1330; the library's
chain from it stopped at 625, gets 35 with this rule and then 0 with `loop_ref_weight_fence` (a fence the hand-written
`for` above does not need).

Failed experiments: the loop index as `s32` or `u32` local with the joined test (625); a `bit` local computed before the
`if` (225: the index becomes block local and takes `$a0`, pushing the first parameter to `$t0`).

One function; a controlled result for the steps' scores, not for how common the shape is.
