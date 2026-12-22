---
title: kmc record table reversed fill
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 154-instruction N64 record release routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile).
It walks a table of 0x38-byte records twice with a two-step counter (recursing on each linked id, then relinking it),
and ends by clearing two halfwords of its own record. m2c declared the table `extern char D[];` (and a second symbol two
bytes into the row) and wrote every access as `*(s16 *)((D + a * 0x38) + i * 2)`. The last loop came out as m2c's
reversed fill: `p = D2 + a * 0x38; ...; i = 1; ...; do { *(s16 *)p = -1; i -= 1; p -= 2; } while (i >= 0);`.

After the library's steps (walk_counter_for, product_local_inline, cfg_integer_lifetimes, statement_slide:
2145 -> 805), the rows were the first loop's preheader (the table address hoisted into its own saved register, an offset
giv stepped beside a pointer the body re-adds) and the last loop's `li $a1, -1` / `li $s1, 1` in the wrong order.

The rule, read in GCC 2.7.2's loop.c:
- For `D + a * K` on a `char` array, expand puts the symbol in a pseudo that `move_movables` hoists as its own
  invariant. The address then splits into two givs (an offset stepped by 2, and `addu` with the hoisted base in the
  body). A declared record array keeps the symbol inside the element's address, so loop.c reduces one pointer giv and
  the hoisted constant (`li -1`) lands before the giv's init, as in the target. This is the expand difference
  `char_extern_row_arrays` documents, seen here inside a loop with a column index.
- `check_dbra_loop` reverses `for (i = 0; i < 2; i++) D[a].v[i] = -1;` (one store, non-invariant address, the
  `giv_count + biv_count + num_mem_sets + num_movables + 2 == insn_count` test) and emits the counter's new start
  before `loop_start`, after the hoisted `-1` (the same order as the agbcc finding,
  docs/learnings/finding/agbcc-countdown-loop-counter-init-after-hoisted-invariants.md). On the `char` sum the extra
  symbol movable fails that test, so the loop isn't reversed at all.

The source change, and the measured result before and after (scores, the judge used):

Standalone judge (fast_judge), confirmed by the app's compile_and_diff:
- `typedef struct { s16 v[28]; } Rec; extern Rec D[];` with the first loop as `D[a].v[i]` (read and store), the other
  uses cast back (`(char *)D + a * 0x38`): 805 -> 320.
- The last loop typed but still counting down, `for (i = 1; i >= 0; i--) D[a].v[i] = -1;`: 320 -> 170 (only the two
  `li` swapped: sched1 breaks their equal priority by original order, and the written counter init is the older).
- The last loop written forward, `for (i = 0; i < 2; i++) D[a].v[i] = -1;`, the pointer local and the second symbol
  dropped: 170 -> 0.

Failed experiments that would otherwise be repeated:

- Casts on the use instead of the declaration: `((s16 (*)[28]) D)[a][i]`, `((s16 *)((char *)D + a * 0x38))[i]`,
  `*(s16 *)((char *)D + a * 0x38 + i * 2)`: 1690 each for the last loop (not reversed). The declaration has to change.
- Forward loops on m2c's second symbol: `((s16 *)(D2 + a * 0x38))[i - 1]` and variants 1690; `extern s16 D2[][0x1C]`
  with `D2[a][i - 1]` 450. The loop has to index the table's own base symbol.
- `for (i = 0; i < 2; i++) D[a].v[1 - i]` 1620; `i = 2; while (i-- > 0)` 490.
- A 2-D row array, `extern s16 D[][0x1C];` and `D[a][i]` everywhere: 405, every instruction right but the first loop's
  table address loaded before the hoisted `-1`. The record struct (the one this function's matched callees declare)
  is exact.
- Every child of the current library (590 JSON rules, all 1253 modules by name) on the 805 and 320 sources: none better.
  The repair is on the repair list (request 1797936038-6b27: extend `char_extern_row_arrays`).

What is controlled evidence and what is one function:

The pass order and the reversal conditions are read in the compiler source. The scores, and the 2-D array that came out
405 where the struct was exact, are from one function.
