---
title: A loop that prints through TABLE[i + 1].member has no biv, so the target recomputes the element address each pass
kind: finding
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 216-instruction N64 results printer (655 saved -> 0): two counted loops over the players, each making five calls per
pass that read a menu record one past the counter and a byte of a small sorted array in the frame. The target computes
`addiu $s2,$s4,1; sll; addu; sll; addu $s0,$s0,$s5` at the top of every pass, keeps the sums in saved registers across the
calls and ends the pass with `move $s4,$s2`. m2c writes it as two pointers set at the top of the body.

The source change, and the measured result (the isolated app judge; the final source confirmed by the app):

| form of the exact source | score |
|---|---|
| `T[i + 1].text[k]` and `order.b[i]` at every use, `i++` in the `for` | 0 |
| `b = &order.b[i];` held, `*b` read | 755 |
| `next = i + 1; ... i = next;` | 1181 |
| `row = (i + 1) * 0x24 + (char *) T;` held, raw reads | 1925 |
| `Row *row = &T[i + 1];` held, `row->text[k]` | 3353 |

Why, read in the pass dumps:

- `&T[i + 1]` is folded while it is expanded to `i * 36 + (T + 36)`. Nothing computes `i + 1`, so `i++` stays an add, `i` is a
  biv, and loop.c reduces the pointer to a walked register (`addiu $s4,$s4,0x24`).
- Through a member subscript the expander computes `i + 1` at each use. cse keeps the first and turns `i++` into a copy of it.
  A copy is no biv step, so the loop has no biv, no giv, and the address is built again each pass, as in the target.

So a target that scales `counter + 1` afresh each pass and then copies that sum into the counter wants the subscript at
every use, not a pointer. Typing m2c's pointer without removing it makes the score worse, not better.

Two smaller edits the same source needed (library families have both):

- `sec = (s32) (t * K) % 60;` as `sec = t * K; sec %= 60;`: 190 for one remainder, 3441 for both (`dividend_in_place`).
- `count = count - 3 + (a + b);`, all `u16` members, folds the constant into the sum (`ori 0xfffd`, 560); `n = count - 3;
  count = n + (a + b);` keeps the target's `addiu $v0,$v0,-3` (0; `constant_in_local_addend`). `count -= 3; count += a + b;`
  leaves an extra `sh` (100).

Failed experiments that would otherwise be repeated:

- Where the counter is cleared (before the sort call or in the `for`) does not matter once the rest is right: both 0.
- An `s8` local for the minutes (the saved best's) costs 495.
- The exact source under build 0004 with the same flags scores 6845.
