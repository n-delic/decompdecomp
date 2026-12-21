---
title: narrow parameter and its copy both read the argument register
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 45-instruction N64 string drawer, `(u8 *font, u8 *text, s16 startX, s16 y)`: one glyph a loop pass, `x += draw(font, x,
y, *text - 0x20)`, and at a newline `x = startX; y += *font`. The project's default is KMC GCC 2.7.2; this function was
built with SN GCC 2.7.2 (`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`), so the saved best (185 under KMC)
could only be tuned the wrong way. The target copies `$a2` into two saved registers: `addu $s1,$a2,$zero` in the
prologue, after `addu $s2,$a3,$zero`, and `addu $s4,$a2,$zero` in the entry guard's `beqz` delay slot.

The rule, read in the `.rtl` and `.combine` dumps: a narrow parameter is two pseudos in GCC 2.7.2, the incoming word
(`reg:SI 83`, from `$a2`) and the converted `reg:HI 82`. `s16 x = startX;` with both of them `s16` is a plain HImode
copy, and cse writes its source as the incoming word too. The word then has two readers, so combine folds it into
neither, it is allocated `$a2` itself, and both saved registers are copied from `$a2`. A narrow parameter with one
reader (`y`) has its word folded into the conversion instead. With `s32 startX` the word IS the variable: it takes the
saved register, and the local is copied from that (`move $s1,$s4`), in declaration order.

So one argument register copied into two different saved registers means a narrow parameter copied into a local of the
same type. The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` under the profile above; the 0 confirmed by an exact `compiler_experiments` trial and `suggest`.

| step | score |
|---|---|
| saved best (m2c, `s32`, shift pairs, a `do { } while (0)` fence) | 165 (185 under KMC) |
| fence opened (`start/plain.c`) | 125 |
| `text += 1` below the call (`loop_step_slide`) | 65 |
| the shift temporary set at the loop top (`loop_top_cursor_copy`) | 60 |
| the second copy of the parameter dropped (`mirror_local_drop`) | 45 |
| parameter and local both `s16` (`narrow_parameter_copy_pair`, new) | 0 |

Written by hand in one go, the plain `if (*text) do { ... } while` or `while (*text != 0)` with `s16 startX, s16 y` and `s16
x = startX;` is exact too, with no scaffolding.

Failed experiments that would otherwise be repeated:

- From the 45 form: the parameter alone `s16` 600, the local alone `s16` 45. Only the two together are exact.
- With the fence still in, the same edit gives 30; before the loop's step is moved it makes the score worse (125 -> 260).
- `while (*text != 0)` with the parameter itself as the pen and the local as the kept start (`s16 startX = x; ... x +=`): 30,
  the prologue's `$a2` and `$a3` moves the other way round; with `s32 y` it is exact again.
- `s32 startX` with `s16 x`: 45. `*text++` inside the call's argument: 410.
- The exact source scores 920-930 under the project's KMC profile and 390-520 under `sn-n64-272-0004`: find the
  profile first.

What is controlled evidence and what is one function:

One function; the dumps of the `s16` and `s32` spellings differ only as described. The app kept the 125 form under this
profile but repaired it with 32 compiles only, and `loop_step_slide`'s child is the 41st, the next one the 56th: close
attempts now get a larger allowance (`neighbour_levels.CLOSE_BUDGET`).
