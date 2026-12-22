---
title: A libc memset's m2c draft needs byte stores, the loop's own test as guard and a post-decrement count (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: pointer_step_word_store_byte, stale_flag_do_while_guard, countdown_copy_postdec_while
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 libc `memset` (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): when the fill value is 0 it
stores bytes up to word alignment (`andi $a3, $a0, 3`, a loop of `sb $zero` while `n != 0 && i > 0`, leaving at
`i == 4`), then words while `n >= 4`, then bytes of the value with `addiu $a2, $a2, -1; li $v0, -1; beq $a2, $v0`.
The autopilot's m2c draft had stalled at 450 (the Deep Permuter's library gave no improving child, pinned 0.6.716
and current 0.6.1128 alike).

The source change, and the measured result before and after (scores, the judge used):

Written plainly from the target it was exact at once:

```c
void *memset(void *s, int c, unsigned int n) {
    char *p = s; int *w; int i;
    if (c == 0) {
        i = (int) p & 3;
        while (n != 0 && i > 0) { if (i == 4) break; *p++ = 0; i++; n--; }
        w = (int *) p;
        while (n >= 4) { *w++ = 0; n -= 4; }
        p = (char *) w;
    }
    while (n-- != 0) { *p++ = c; }
    return s;
}
```

From the saved draft (app judge through `fast_judge.py`), three edits, each an improvement alone:
1. the byte stores m2c typed `*(s32 *)var_t0 = v;` (cursor stepped `+= 1`) as `*(s8 *)`: 450 -> 50 (the `sw`/`sb`
   rows);
2. `if (var_v0 == 0) { do { .. } while (var_a2 >= 4U); }`, where `var_v0 = var_a2 < 4U` is m2c's copy of the `sltiu`
   GCC put in a delay slot, as `if (var_a2 >= 4U)`: 50 -> 20 (the flag took `$t1` across the first loop, the target
   reuses `$v0`);
3. `v = n - 1; if (v != -1) { do { ..; v -= 1; } while (v != -1); }` as `while (n-- != 0) { .. }`: 20 -> 0 (GCC counts
   the post-decrement in the count's own register, `$a2`; the copy took `$v1`). Writing `n -= 1; if (n != -1) do ..
   while (n != -1)` on the count itself scores the same.

decomp-repair rules `pointer_step_word_store_byte`, `stale_flag_do_while_guard` and `countdown_copy_postdec_while`
(RetroReversing/decomp-repair#4164) chain the saved best 450 -> 50 -> 20 -> 0.

Failed experiments that would otherwise be repeated:

None needed: the clean source matched first time. The flag edit alone on the draft after edit 1 (tail unchanged) is 20;
the tail edit alone after edit 1 is 30.

What is controlled evidence and what is one function:

One function. The register reasons in 2 and 3 are read from the diff rows, not from allocation dumps (hypotheses).
