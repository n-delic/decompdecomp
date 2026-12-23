---
title: A swap's temporary reused to stage a later index (KMC GCC -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 100-instruction function: it collects free slots into a `u32` stack array in a `for` loop, shuffles it with a swap
loop (two calls that pick indices, `count * 4` passes), clamps a count with `divu`, then writes a pointer into a record
table at each picked index (`lw $a0, 0($a1)`, `sll $v0, $a0, 3`, `lui $at`, `sw`).

- The profile needs `-g` (as the nearest matched neighbours do). Without it a plain typed rewrite scored 468, with it 148.
- A frame 0x18 too large under `-g` was the array size: `u32 sp10[16]` beside the other locals.
- `sll $s5, $s2, 2; beqz $s5` is a `lim = cnt * 4;` local (without it: `$v0` then `move $s5, $v0`).
- Last four register rows (20): the target walks the array in `$a1` and loads the index into `$a0`. The last loop
  stages the element in the swap loop's temporary, `tmp = sp10[i]; table[tmp].owner = body;` (0). A fresh or other
  reused local gave 20 or 65. The library rule `swap_temp_index_stage` offers this step.

From the saved best (900 under `-g`), `prove_chain.py --families all` reached 20 in three steps and two more runs;
the staging was the one missing step.
