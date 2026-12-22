---
title: A string copy's source pointer is const, and its first byte's store sits at the head of both arms (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 string copy of 36 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: the first byte is copied;
after a 0xFF prefix two-byte characters are copied until a zero pair and the pair is written, otherwise a plain
NUL-terminated copy. The saved best was m2c's goto draft at 1000. Target signs: the copy loop's bottom test load
(`lbu $a0, 0($a1)`) sits above the loop's two `sb`s; three bytes live at once in `$v0/$v1/$a0`; `move $a3, $a0` at
entry (the returned `dst` leaves `$a0`); `andi $a0, $v1, 0xff` beside the raw byte; `bne $a0, $v0; sb $v1, 0($a3)`
(the first byte's store in the branch's delay slot); the rotated loop's entry jumps to the second half of the test
(`beqz $v0, <src[1] test>`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff`). The matched source:

```c
u8 *func(u8 *dst, const u8 *src) {
    u8 *d; s32 c;
    c = *src;
    if (c == 0xFF) {
        *dst = *src;              /* or t = *src; c = t; ... *dst = t; */
        src++; d = dst + 1;
        while (src[0] != 0 || src[1] != 0) {
            u8 a; u8 b;
            a = *src++; b = *src++;
            *d++ = a; *d++ = b;
        }
        d[0] = 0; d[1] = 0;
    } else {
        *dst = *src;
        src++; d = dst + 1;
        if (c != 0) { u8 a; do { a = *src++; *d++ = a; } while (a != 0); }
    }
    return dst;
}
```

1. A clean rewrite in the matched neighbour's style (the length function just before it), loads into temporaries
   before the stores and a `do`/`while` for the plain copy: 995.
2. `const u8 *src`: 995 -> 275. sched.c `true_dependence` never makes an RTX_UNCHANGING_P read (expr.c: `*p` with
   `const T *p`) wait for a store that is not unchanging; through a plain `u8 *` every byte load waits for every
   earlier byte store. With it the first scheduler lifts the bottom test load above the stores and the registers
   follow. The library's `const_read` only fires on a load before the prologue's saves (`early_load`), so a leaf
   gets nothing: repair list 1797923637-9940.
3. Each loop's bytes as locals of its own block (`u8 a; u8 b;` inside the `while`, `u8 a;` inside the `if`): 275 ->
   110. The library already has it: `walk_shape_chain` gives 110 from the 275 source.
4. The first byte's store at the head of both arms, storing the load again: 110 -> 0. cse gives both stores the
   byte the first load left in its own register, which now lives across the branch apart from `c`'s
   zero-extension (the `andi` and `$a0`), and reorg fills the `bne` slot with the store found at the head of both
   paths. decomp-repair rule `stored_load_into_both_arms` (#4235, #4238); the chain 275 -> `walk_shape_chain` 110
   -> the rule 0 is checked.

Why the loop entry matters: jump.c duplicates the rotated `while (src[0] != 0 || src[1] != 0)` test at the entry
either way; jump2 then cross-jumps the copy into the bottom test when both load `src[0]` into the same register
(ours: `lbu $v0; j <bottom bnez>`). With the bottom load in `$a0` only the `src[1]` half is identical, which gives the
target's `beqz $v0, <second test>`. So the entry shape is a register-allocation consequence, not a loop spelling.

Failed experiments that would otherwise be repeated:

- `c = *dst = *src`, `*dst = c = *src`, `*dst = *src; c = *dst;`, `c = src[-1]`, `u8`/`u32` `c`, `(u8)` casts: the
  zero-extension appears but the first scheduler puts the store before the `li 0xFF` (both the `andi`'s and the
  constant's destinations are set once, so `birthing_insn_p` boosts them next to the branch), the raw byte and
  the constant share `$v0`, reorg cannot move the store past the `li $v0`: 515 at best.
- The store in both arms storing `c` (no separate raw byte): 935. Storing `(u8)c`: 935.
- `c` reused as the plain loop's byte, or as the 0xFF loop's test (`(c = src[0]) != 0`): 125, 610.
- `for (;;)` or `for (; test;)` for the `while`; `*d++ = *src++` pairs; `d[0] = src[0]; d[1] = src[1];`: same or worse.
- `prove_chain --families all` from 110: no child of 336 improves (before the rule existed).

What is controlled evidence and what is one function:

One function. The `true_dependence` rule and the `birthing_insn_p` boost are read from the compiler's source
(`gcc-2.7.2-kmc-source/sched.c`) and match the dumps (`passes.py`: the ready lists at T-2..T-4 of block 0); the
reorg and cross-jump explanations are hypotheses consistent with the dumps.
