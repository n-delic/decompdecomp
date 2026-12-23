---
title: old_agbcc EEPROM write: buffer cursor, and a poll loop with a byte flag symbol and a cast mask
kind: function
compiler: old_agbcc -mthumb-interwork -O1
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 114-instruction GBA EEPROM write routine, `old_agbcc -mthumb-interwork -O1` (the profile of the matched read
routine beside it; applied to this function only). It fills one `u16 buffer[0x52]` backwards through a `u16 *`
cursor (`*ptr-- = v`), starts a DMA, then polls the status word until it is ready, with a timeout flag in IWRAM set
by an interrupt: `while (!(*(volatile u16 *)REG & 1)) { if (flag) { if (!(...& 1)) result = 0xC001; break; } }`.
The target loads the flag's address and the loop's `1` into registers before the loop (`movs r3, #1`, `ldr r2`), and
loads a second, fresh `movs r1, #1` for the inner test.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. m2c's draft (split frame cells, `goto` loops) scored 1827 at best; the typed rewrite with the
matched read routine's cursor shape scored 580 (1715 under `agbcc`). From there:
- the flag as `extern u8 D_0300385C;` (no `volatile`, a symbol and not a literal cast) instead of
  `*(volatile u8 *)0x0300385C`: 385;
- `if (!(u8)(*(volatile u16 *)REG & 1))` for the inner test: 215;
- both: 0. The cast stops the inner mask reusing the register that holds the hoisted `1`.

Library rule `thumb_poll_flag_symbol_byte_mask` makes both edits as one child (decomp-repair #5171).

Failed experiments that would otherwise be repeated:

`agbcc` at `-O1` (1715). An `extern` declaration inside the `while` body instead of the function's head or a block
around the loop (3450). `volatile u8 *done` in a local (580). `do { ... } while (!flag)` with `goto` (1445).

What is controlled evidence and what is one function:

One function. Why the mask cast and the symbol work was not read from the compiler's passes.
