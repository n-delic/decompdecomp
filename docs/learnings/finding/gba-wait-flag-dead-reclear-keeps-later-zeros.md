---
title: GBA wait-flag loop: a dead re-clear keeps later zero stores on their own register (agbcc -O2 second cse)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 126-instruction screen-wait routine (a fade set-up, a `do {..} while (running);` loop that clears `running` on a key,
then a fade-out that stores `0` to a halfword). The target loads a fresh `movs r1, #0` for that store; ours stored the
flag's register (`strh r4`), because the second cse pass (flag_rerun_cse_after_loop, on at -O2) knows `running == 0`
after the loop.

Measured with the app's judge, from the typed source:
- as written: 560 (the zero store and its registers).
- `if (running) running = 0;` after the loop: 0. `running++;` or `if (running) running++;` also 0.
- `-fno-rerun-cse-after-loop` with no source change: 0 too; the dead re-clear keeps the project's default flags.
- No change (560): `(void) running;`, `running = running;`, `if (running) ;`, `running += 0;`, an inline helper for the
  wait loop, `goto` loop, `for (;;)` with `break`, `do {} while (0);` after the loop, a `u16` or `u8` zero local.
  `else if` for the two key tests: 10 (one branch target).

Other source forms of the same function needed first: typed record at the fixed address, the fade level
(`u8 v = 0x1F;`) declared before the two flag words are loaded, and `p = &rec; v = 0x1F; z = 0;` locals in the fade-out.

Controlled for this one function. Rule: `thumb_wait_flag_dead_reset` (decomp-repair #5163).
