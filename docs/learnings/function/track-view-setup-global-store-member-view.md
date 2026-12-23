---
title: a scalar global store kept above the next record load by writing it as a member
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-23
---

An N64 track view setup function of 181 instructions (hydro-thunder func_801D94B8), KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. In each arm of an `if`, three record table values are stored to globals, each from a
separately loaded `effectSlots[i].model`.

Source changes, judged by the app's judge:

- m2c draft (saved best): 3288. Plain typed rewrite (record array `effectSlots[]`, `Off2` stack vector): 2900; with
  `-g` added (empty delay slots after `bnez`, `j` and `jal`): 1455.
- Three globals the function copies a vector to, declared as one `f32 D[]` array (library family
  `scalar_extern_run_array`): 590.
- The scalar height store in both arms kept above the next record load, as `extern f32 H[]; H[0] = v;` or
  `((struct { __typeof__(H) m; } *) &H)->m = v;`: 0. Rule `global_word_store_before_table_load_member` writes the second.

Failed: `(&H)[0] = v`, `((f32 *) &H)[0] = v` and `*(f32 *) &H = v` all stay at 590: only a member or array-element
store makes sched.c's `true_dependence` keep the later member load below it (hypothesis from the measured results,
not traced in the dumps).

Controlled: the spellings above on this one function. `-O2` without `-g` scores 1440 on the matched source.
