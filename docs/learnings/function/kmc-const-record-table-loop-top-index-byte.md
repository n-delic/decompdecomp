---
title: A record table read above stores is const, its index byte a loop-top local (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

An N64 sound-rate updater (321 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, no `-g`): a `switch` on an
`s16` with three arms, three `for (i = 0; i < 6; i++)` loops over a 12-byte rate table (`u8 id` at 0, `u32 percent`
at 8) and a 12-byte channel table (`u8 on`, `u32 time`, `u32 step`), each loop writing `C[T[i].id]`. m2c's draft
spelled every table as `char` externs per field with byte offsets (saved best 15930).

The source change, scored with the app's judge (fast_judge, then `compile_and_diff`):
- Typed rewrite from the target (records, the `switch`, `s16 i`, `u32 n`): 5325. The dispatch `beq 1; slti 2; beql; beqz`
  is the `switch`'s decision tree.
- A loop over a one-entry zone table whose test is `sll 16; beqz` (continue while the counter is 0): the bound is
  unsigned, `i < sizeof(Z) / sizeof(Z[0])` with `extern Zone Z[1];` (`1U` and `i == 0` alike); a signed `i < 1` is 200 worse.
- Branch polarity of `if (G >= 0x10) { .. } else { G++; }` (the target's `bnez` takes the increment): library
  `branch_orientation`.
- The id read once into a `u8 id` at the top of each loop body, `C[id]` for every use: the target loads it in the loop's
  first block (before the clamp's branch) and reuses `id * 12`; inline, it is loaded again after the division. 3000 -> 1180
  (with the table already const).
- The chained store `C[id].step = C[id].time = q;` (time stored first) as `n = q; C[id].step = n; C[id].time = n;`
  (or `C[id].step = q; C[id].time = C[id].step;`): 885 -> 0; the library's `chained_assignment_split` offers only the
  `time`-first split (40).
- `extern const Rate T[];`: the target loads `percent` and `id` above the flag store and the `G = 0x40` store in the
  same loop; GCC 2.7.2's scheduler moves a load above a store only when the load is RTX_UNCHANGING_P (a `const`
  declaration). With every other edit in place, `const` alone: 805 -> 0. With it, the statement order in the loop is
  the natural one (`id = T[i].id; C[id].on = 0; G = 0x40; n = T[i].percent * G / 100;`, `G` read back and folded to
  `sll 6`); without it, the nearest order is 60 (the hoisted `0x40` lands after the `/ 100` magic constant).

Failed experiments: `-g` added to the profile (6845 against 5325 at the typed rewrite); `* 64` in place of `* G` (60 at
best, without `const`); every order of the four statements at the loop top without `const` (18 orders, 60..2535).

Controlled: `const` alone on the matched source's predecessor (805 -> 0), and the widened rule
`const_extern_read_table` (decomp-repair #4827, record tables read with `lbu`/`lw`) produces exactly that child. The
loop-top id local and the other split order are on the repair list. One function.
