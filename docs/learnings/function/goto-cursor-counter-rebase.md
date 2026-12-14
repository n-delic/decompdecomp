---
title: goto cursor counter rebase
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 47-instruction N64 function (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) copies a
0x38-byte record into a frame array (`movstrsi` 16-byte loop plus a two-word rest), then for each of three 16-byte
rows stores three `>> 3` bytes, a zero and 100, and calls a helper with the array. The target keeps 100 in `$a2`
across the loop and advances the row pointer with one `addiu $a0, $a0, 0x10` in the loop branch's delay slot. The
saved best (500) was m2c's goto loop: counter bumped first, `p = sp10; ... p += 0x10;` walk, a literal `0x64` store,
and the rest as two word temporaries.

The source change, and the measured result before and after (scores, the judge used):

All with `fast_judge.py` (the app's judge-worker), confirmed by `compile_and_diff` (matched).
- `do { p = sp10 + i * 0x10; ...; i += 1; } while (i < 3);` with the constant in a local set before the loop, the
  stores in offset order (8, 9, 0xA, 0x10, 0x11) and `*(words2 *)dst = *(words2 *)src;` for the rest: 0.
- Ablations from the 0: cursor walked instead of rebased 1201; literal 100 instead of the local 250; increment
  first 170; 9/0xA swapped 40; the rest as two word temporaries 450 (20 when the rest stays as the saved best's
  temporaries). Call arguments did not matter.
- From the saved best, the rebase inside the goto loop is 1245 and a plain `do`/`while` with it 595: loop.c only
  strength-reduces `sp10 + i * 16` into the delay-slot `addiu` when it sees a real loop.
- decomp-repair family `goto_cursor_counter_rebase` offers the whole combination as one child: 500 -> 0 from the
  exact saved best (`decomprepair propose --only goto_cursor_counter_rebase`).

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the saved best stalls at 370 (`wrapper_boundary_shift`); the matched neighbour's
spelling (cursor walk in a `do`/`while`) gives 1201: the offsets are rebased off 0x21.

What is controlled evidence and what is one function:

One function. The loop.c point (no strength reduction of a goto loop) is the compiler's documented behaviour, not
measured beyond this function.
