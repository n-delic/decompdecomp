---
title: global reads through a volatile cast, and a declared-volatile extern between them (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: an 80-instruction N64 mode-switch handler. When the screen mode is 5 and a button bit
is set, it indexes a racer-state table by a byte of an input record (`*input * 0x8B4`), copies six controller and
settings globals into that record's fields (three halfwords, four bytes), sets the mode and the player count, and calls
four per-racer updates with `(state, input)`. Three of the six source globals load through their address
(`lui $v0, %hi(G); addiu $v0, $v0, %lo(G); lbu $a2, 0x0($v0)`), the others the usual way (`lui $a3, %hi(G);
lbu $a3, %lo(G)($a3)`).

The source change, and the measured result (the app's judge through `fast_judge.py`, then `compile_and_diff`):
- m2c's draft read the index through `s32 *p = &G` (a `lw`): retyped to the global's `u8 *`, 1940 -> 1795
  (`global_address_table` in the library makes an equivalent step).
- The `lui; addiu; load 0x0(reg)` form is a read through a volatile cast: `X = *(volatile u16 *)&G;`. GCC 2.7.2 folds
  `%lo` into the load of a plain global and of a global *declared* volatile (checked with `compile_snippet.py`: `extern
  volatile u16 B; X = B;` gives `lui; lhu %lo(B)`), and keeps the address in a register only for the cast.
- m2c passed two stray arguments to a two-parameter callee (`$a2`/`$a3` held the two byte globals just stored):
  `callee_arity_trim`. The trim alone is worse (1795 -> 2275), the three casts alone in m2c's statement order worse
  (2215), together 1595.
- The stores in the target's order (the volatile casts pin their reads in source order): 700.
- The one plain byte global the target loads between two volatile-cast loads declared `extern volatile u8 G;`: 700 -> 0.
  Two volatile references always depend on each other in the scheduler, so a volatile load keeps its place between its
  volatile neighbours, while a plain load is lifted above them (the plain declaration put it before the first cast read;
  hypothesis from the scheduler's rules, not read in sched.c).

Every combination of the four edits from 1795 (arity, casts, declaration, order): only all four give 0; arity+casts
1595, +order 700, +declaration 0. decomp-repair #4300 adds `addressed_global_read_volatile_cast`,
`interleaved_plain_load_extern_volatile` and `volatile_read_statement_swap` (two volatile-cast reads in the wrong order
with a statement between them, which no single move of `store_run_move` fixes: 80 -> 0). With them and the library's
modules a greedy chain plus one pair (callee_arity_trim with the casts) goes from the saved best to 0.

Failed experiments that would otherwise be repeated: a full grid of the six copy statements' order with plain reads
(570 at best, nine orders compile identically); every destination global (and the mode byte) declared volatile, 512
combinations (no change from 300); reading the call's extra arguments back from the stored globals instead of the
sources (same 300). The extra arguments were the whole last step (300 -> 0).

What is controlled evidence and what is one function: the address forms (plain, declared volatile, volatile cast) are a
controlled snippet; the rest is one function.
