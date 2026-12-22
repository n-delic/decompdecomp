---
title: A row pointer and a stepped cursor over a float table are one typed f32 [][8] table read by index (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 59-instruction N64 timing helper. After a call returning a float and three guards, it
stores the float into a row of 32-byte records (`sll $a0, $s0, 5` plus the table's `lui/addiu`) at the column a byte
table gives, then loops over the earlier columns subtracting each from that one (`sub.s`), with the column count
re-read from the byte table on every pass, and finally increments the count. The saved best (an m2c draft, 430) had a
`char` table, a row pointer local `temp = (f32 *)((arg0 << 5) + D)`, m2c's stepped cursor `var_a0 = temp; ... *var_a0;
var_a0 += 1;` and a two-word frame pad. Only four register rows and the order of the table address build differed:
the target computes the row sum into the register that becomes loop.c's cursor and copies it for the row base.

The source change and measurements (app judge, `fast_judge.py`, confirmed with `compile_and_diff`): plain C, exact at
once with no pad:

    extern f32 D_800E47E8[][8];
    D_800E47E8[arg0][D_80097994[arg0]] = t;
    for (i = 0; i < D_80097994[arg0]; i++) {
        D_800E47E8[arg0][D_80097994[arg0]] -= D_800E47E8[arg0][i];
    }
    D_80097994[arg0]++;

The cursor and the row's two registers are loop.c's reduction of `D[arg0][i]`, not the game's. Reduced to the two edits
that matter, from the saved best: (a) the cursor folded back into `temp[i]` in a `for` loop: 455 alone; (b) the row
pointer local replaced by `D[arg0]` on the typed table, with the cursor kept: 530 alone (the type with `temp = D[arg0]`
kept: 430). Both together: 0. The frame pad is not needed once the source is plain.

The library reaches the match by another path from the saved best, already in decomp-repair 0.6.716:
`symbol_address_local` (430 -> 35) then `single_use_inline` (35 -> 0), with `prove_chain.py --families all --max-judged
0` (about 470 judged). With the default 400 cap the chain took `counted_loop_chain` (15) at step 2 instead and stopped;
the Deep Permuter had run only on an older 820 seed (5 minutes, 371 variants) and not since the 430 best was saved.

Failed experiments: the index loop through a cast byte row, `((f32 *)(D + (arg0 << 5)))[i]` (1161); the typed table
with the row pointer local kept (455).

Controlled evidence: one function. First move for a draft with `(arg0 << K) + D` row arithmetic and a stepped float
cursor: type the table as rows (`f32 [][1 << (K - 2)]`) and write every access as `D[row][col]`.
