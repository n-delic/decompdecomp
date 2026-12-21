---
title: IDO -O1 near misses of 400-1200 that were one source shape each (row subscripts, dead register temps, materialised addresses, narrow float casts, while-loop reloads)
kind: finding
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Ten functions of an N64 racing game, 150-381 instructions, judged with IDO 5.3 (and 7.1, same scores)
`-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. Each sat at 410-1170 after the
sweep's lift and its families; almost all the rows were register rows. IDO -O1 numbers its temporaries by when values
are freed and by what each expression's tree looks like, so one wrong shape moves every register after it.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (fast_judge / judge-worker), each confirmed by the app's compiler_experiments trial (EXACT) and saved:
- `T[i + (r * 5)]` flat subscripts of two byte tables read in one expression: one index sum CSE'd or its `addu`
  operands swapped. As `(&T[r * 5])[i]` (or 2-D `T[r][i]`) at every site: 410 -> 0 (two of four sites alone: 2315).
  decomp-repair rule `flat_row_index_row_pointer`.
- `((f32 *) D)[i * 11]`: IDO multiplies by 11 and shifts into a new register; the target multiplies by 0x2C in one.
  `((f32 (*)[11]) D)[i][0]` (or `*(f32 *)(D + i * 0x2C)`): 695 -> 0. `i * 11 * 4` does not fold. Rule
  `strided_cast_subscript_row`.
- m2c's `a = b = temp_s2 = x;` with `register u8 temp_s2;` never read: the dead register local takes an extra `$s3`
  save. Dropped: 551 -> 0, and a twin in another overlay. Rule `chain_dead_temp_drop`.
- `sp26 = G = 1;` where the target stores through `lui; addiu r, %lo(G); sb 0(r)`: a plain store folds `%lo(G)`.
  `sp26 = 1; (&G)[0] = 1;` (any `*(T *)&G`): 665 -> 100; then a split `T[i] = 1; v = 1;` as the chain the twin arm
  had, `T[i] = v = 1;`: 100 -> 0. Rules `materialized_global_store_split`, `literal_store_pair_chain`.
- `v = (s32) f / 64;` where the target truncates the converted float (`mfc1; sll 16; sra 16`) before dividing:
  `(s16) f / 64`: 825 -> 0. Rule `float_int_narrow_cast`.
- A compare's operand order sets the free order: `(sp24 = b - a, sp24 > limit)` for m2c's
  `(t1 = b - a, sp24 = t1, (limit < t1) != 0)` with its address temp inlined (947 -> 130), then `sp20 > limit` for
  `limit < sp20` (130 -> 0, `relational_operand_mirror`). The comma-temp inlining is on the repair list.
- m2c's rotated goto loop (step and `if (==) return 0; goto loop;` at the bottom) is a `while (!=)` with the step at
  the end of the body: a while's continue label before the bottom test makes IDO reload the tested local from its home
  (`lw $t0, 0x54($sp)` between the step's stores). A `for` with that step is 520 (the step shares the test's block):
  1170 -> 0. On the repair list (needs a body capture).
- `f(D_80094708 + 4)` where the target builds `lui/addiu %lo(S+4)` in two instructions: IDO -O1 never folds the
  constant (`&D[4]`, casts, a real struct member: all 800); only a symbol of its own at that address, `D_8009470C`,
  matches: 800 -> 0. On the repair list.

Failed experiments that would otherwise be repeated:

- Spelling `sp1C`/`sp20` reads of an 8-byte record (struct, `<< 3`, swapped sum, `[i*2+1]`) or the condition's types:
  all 210, invariant; the cause was the compare's operand order before them.
- Splitting a `for` header over several lines changes nothing: the whole header is one line for `-g3`.

What is controlled evidence and what is one function:

Each shape is measured on one function (two for the dead temp), every edit judged alone and with its partner; the
compiler facts (no constant folding into `%lo` at -O1, CSE within an expression, continue-label block split) held in
every variant tried.
