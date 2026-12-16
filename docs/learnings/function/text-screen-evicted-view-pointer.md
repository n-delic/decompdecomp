---
title: text screen evicted view pointer
kind: function
compiler: SN GCC 2.7.2 build 0001 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 434-instruction N64 high-score text screen (SN GCC 2.7.2 build 0001, `-G0 -mips3 -O2 -mgas -meb -mhard-float`)
that fills a text buffer, then writes 60 rows of a record view of that buffer and of a records table in one loop,
then draws it and runs a menu loop. Three sessions stalled at 145 with two register pairs exchanged: the early buffer
pointer against the records base (`$s4`/`$s5`), and the space constant against reload's register (`$s6`/`$s7`).
See [text-screen-second-set-priority-and-spill-register](../experiment/text-screen-second-set-priority-and-spill-register.md).

The source change, and the measured result before and after (scores, the judge used):

Two edits, judged with `fast_judge` and confirmed by the app (`compile_and_diff`, linked bytes identical):
- `Line_10B0 *lines;` with `lines = LINES;` (the macro `((Line_10B0 *)(runOptionsMenu + 0x618))`) set just before
  the first call, and the loop's `LINES[i].a` written as `lines[i].a`: 145 to 130. decomp-repair `evicted_view_pointer`.
- The second half's reuse of `text = BUF;` given its own local (`msg = BUF;`, both draw calls pass `msg`): 130 to 0.
  decomp-repair `local_web_split` makes this edit. Alone, from the 145 best, it scores 560: the early `lui` sinks
  below the call. Only after the first edit does it pay off.

Why it works, read from GCC 2.7.2's `global.c` and `reload1.c` (SN's copies differ from KMC's only cosmetically):
- find_reg's second pass takes the lowest free register. The space constant is allocated last, so it gets `$s6`,
  and `$s7` stays unused.
- `order_regs_for_reload` ranks reload's spill-register candidates once, at its start: unused registers first, then
  the least-used ones. So `$s7` became reload's register, which is the 145 source's order.
- `lines` is set to a constant (REG_EQUIV) before the call and used once after it, to start the loop's record cursor,
  so it must take a saved register. Its priority falls between the records base and the space constant, so it takes
  `$s6` and the space constant moves to `$s7`.
- With no register left unused, reload takes the least-used one, `lines`'s `$s6`. It evicts `lines` and writes the
  address back at its one use (the same `lui`/`addiu` into `$t1`). The pointer leaves no instruction of its own.
- The same new allocno also lowers the early `text` pointer below the records base once the second half has its own
  local, which fixes `$s4`/`$s5`.

Failed experiments that would otherwise be repeated:

Where the pointer is set is part of the match: just before the first call, after the zero stores, 0; before `text`
also 0; before the zero stores, or as the declaration's initialiser, 2042; before the main loop, not crossing the
call, 560. Other compilers on the 145 best: KMC GCC 2.7.2 `-G0 -mips3 -O2 -mgp32 -mfp32` scored 550 (its assembler
writes `$at` and nops differently) with the same two pairs exchanged; SN 2.8.1 scored 20834, PM GCC 2.8.1 12772 and
EGCS 1.1.2 47053. The function's compiler was right; the source was missing a variable. The earlier entry lists the
rest (second sets, fences, copies, a pointer to the records base, a named space local).

What is controlled evidence and what is one function:

One function. Where reload picks its register is general GCC 2.x behaviour, read from the source. Whether another
function's exchanged saved registers come from an evicted constant-address pointer is a hypothesis to test with the
family on its own.
