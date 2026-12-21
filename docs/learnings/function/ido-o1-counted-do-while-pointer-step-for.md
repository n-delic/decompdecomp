---
title: IDO -O1 counted do-while whose store steps the pointer, written as the for loop (185 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
families: do_while_post_step_for, do_while_post_step_comma
---

## What the function looked like and the exact compiler and flags

An N64 puzzle game (IDO 5.3, `-O1`), a 152-instruction leaf that fills a 16x16 byte table from a float formula:
two counted loops over stack counters, the inner one storing through a stack byte pointer. m2c and every earlier
agent wrote the inner loop as

```c
sp34 = 0;
sp28 = ...;
do {
    ...
    *sp1C++ = (s8)(u32)((f64)sp24 * D_800DDF00);
} while (++sp34 < 0x10);
```

The saved best stood at 185 for days (seven sessions): seven register rows at the inner loop's tail, the target
loading the counter into `$t6`/`$t7` and the pointer into `$t8`/`$t9`, ours the reverse. Every instruction and the
frame were already right.

## The source change, and the measured result before and after

IDO `-O1` (ugen, no global optimiser) reloads each stack variable for its step in the order the steps are written,
and hands out temporaries in rotation. m2c's spelling steps the pointer in the store, before the test's `++sp34`, so
the pointer got the first temporaries. The original stepped the counter first:

```c
for (sp34 = 0; sp34 < 0x10; sp34++, sp1C++) {
    ...
    *sp1C = (s8)(u32)((f64)sp24 * D_800DDF00);
}
```

185 -> 0 in the app's judge (`fast_judge.py`, confirmed by `compile_and_diff`). The same do-while with both steps in
its test, `} while (++sp34, sp1C++, sp34 < 0x10);`, is also exact, as is the outer loop written as a `for` too.
The `for`'s first test is the do-while's always-true one because the counter starts at a literal that satisfies the
literal bound, so IDO emits no extra branch at `-O1` here.

The "operand" row the judge showed (`lui %hi(D_800DDF04)` in the target, `%hi(D_800DDF00)` ours, the two words of
one double) was only a relocation label: it scored nothing once the registers were right, and renaming the symbol
(tried by an earlier agent) scored 335.

## Failed experiments that would otherwise be repeated

- `*sp1C = v; sp1C++;` in the body, the test unchanged: 185 (the pointer still steps first).
- `*sp1C = v; sp34++; sp1C++; } while (sp34 < 0x10);` and the `+= 1` / `= x + 1` spellings: 545 (the test then
  reloads the counter).
- `} while (sp1C++, ++sp34 < 0x10);`: 185.
- Earlier agents: declaration order (222), `register s32 sp34` (2000), a `dummy` local (no effect), renaming the
  double to `D_800DDF04` (335).
- `prove_chain.py --families all` on the saved best: none of 376 children improved; the library could split the
  store's step and move a body step into an existing `for` header, but nothing turned the counted do-while into its
  `for` with the counter's step first.

## What is controlled evidence and what is one function

One function. The rule (IDO `-O1` steps stack variables in written order, rotating temporaries) is consistent with
the other IDO `-O1` notes here (`ido-o1-guard-returns-reload-parameter.md`); decomp-repair
`do_while_post_step_for` offers the `for` (both step orders) and `do_while_post_step_comma` the comma test.
