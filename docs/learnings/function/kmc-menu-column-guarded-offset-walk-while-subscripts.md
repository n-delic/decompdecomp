---
title: A menu printer's guarded byte-offset do-whiles were while loops over s32 T[page][i], and m2c's hi >> 16 an s16 conversion of the variable (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 224-instruction N64 menu-column printer (the function's own profile, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`):
two walks over zero-terminated rows of `s32 T[][5]` and `s32 T[][3]` tables picked by a global page, each entry centred
at x = 0xA5 and drawn at a running `y` stepped by a call's `s16` result, then a few fixed entries. The saved best (1705,
many agents) was m2c's shape: `tbl = (u8 *)T; if (*(s32 *)(tbl + page * 0x14) != 0) { off = 0; do { .. off += 4; .. }
while (*(s32 *)(tbl + page * 0x14 + off) != 0); }`, `hi = 0xA50000; .. f(.., hi >> 16)`, and `(s16)(y2 + 0xF)` written
in two calls. The target's tells:

- `lw $a0, %lo(page)` just before each loop's `bnez`, and no reload at the loop's top: a `while`, whose exit test GCC
  copies above the loop (jump.c `duplicate_loop_exit_test`); cse then carries that load into the next pass's first read.
- `lui $s3, 0xA5` before the first loop, `sll $s3, $s4, 16` before the second, `sra $a1, $s3, 16` at each call, but a
  plain `move $a1, $s0` at the same callee outside the loops: the call converts a variable `x = 0xA5` to `s16` (the
  callee's parameter), loop.c hoists the `sll` out before combine can fold the pair, and outside a loop combine folds it
  for a variable known to fit. m2c's `hi >> 16` is that hoisted shift.
- `addiu $s1, $s1, 0xF` in a call's delay slot, `sll $s0, $s1, 16` once for two calls: `y += 0xF;`, then `y` twice.

The match, written from the target in one go:

```c
s16 getCenteredTextX(s32, s16);   /* the callers' view: the s16 is the conversion above */
...
    x = 0xA5;
    setActiveEntryIndex(gMenuPage == 3 ? 7 : 1);
    func_8006B180(1);
    y = 0x6B;
    for (i = 0; T5[gMenuPage][i] != 0; i++) {
        applyValueByMode(getCenteredTextX(T5[gMenuPage][i], x), y, T5[gMenuPage][i]);
        y += getActiveEntryAdvance();
    }
    y += getActiveEntryAdvance();
    for (i = 0; T3[gMenuPage][i] != 0; i++) { /* the same */ }
    setActiveEntryIndex(gMenuPage == 3 ? 6 : 1);
    y += 0xF;
    ...
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`), scoring version 2, from the saved best as a chain of edits:

| step | score |
|---|---|
| saved best | 1705 |
| `s16` parameter in the callee's prototype (decomp-repair `call_argument_width_prototype`, already there) | 1385 |
| `hi >> 16` as `(s16)x` (`shifted_copy_narrow_argument`, #4285) | 1370 |
| guarded do-whiles as `off = 0; while (..)` (`guarded_offset_do_while_while`, #4285) | 765 |
| `*(s32 *)(tbl + page * K + off)`, `off += 4` as `T[page][off]`, `off++` (repair list 1797929762-3414) | 10 |
| `(s16)(y2 + 0xF)` twice as `y2 += 0xF;` before the first (`repeated_offset_argument_step`, #4285) | 0 |

The written-from-the-target source above was exact at once; the app recorded it (1705 -> 0).

Failed experiments that would otherwise be repeated:

Reverting one feature of the exact source at a time: the callee's parameter `s32` with `x` passed as is 1071 (an explicit
`(s16)x` cast instead is 0); guarded `do-while`s 919; `y += 0xF` written as `y + 0xF` in both calls 10; the first table
read as byte offsets `*(s32 *)((u8 *)T + page * 0x14 + i * 4)` 30; `y += 0xF` moved above the `setActiveEntryIndex`
call 570 (right before the first use, or one call earlier, is 0). In the byte-offset step, the symbol alone in place of
`tbl` is 395, `off * 4` alone 880, both 70, a typed subscript through the local `((s32 (*)[5])tbl)[page][off]` 880:
the base has to be the symbol. A separate `y2` for the second walk changes nothing.

What is controlled evidence and what is one function:

One function. The chain's scores are exact-judge measurements on it; the compiler reasons (the copied exit test, the
hoisted shift that combine never sees) are read from the target's code and the scores, not traced in the dumps.
