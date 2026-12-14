---
title: Symbol-started pointer cursor beside a loop counter is the indexed symbol
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
families: symbol_cursor_counter_index
date: 2026-12-14
---

What the function looked like: a ~64-instruction N64 init routine (two calls, then a 9-entry loop filling a
16-byte record table, then three stores to the first records). The saved best (300) had m2c's cursor
`p = (s32 *)buf; do { tbl[i].ptr = p; ...; do { i += 1; p += 8; } while (0); } while (i < 9);` and set its base
local `v = (Rec *)&tbl;` a second time after the loop. Symptoms: the preheader's `lui/addiu` of `buf` came first,
before the hoisted constants (target: constants, then the table base, then `buf` last); and the tail's two
address registers (`$v1`/`$a1`) were swapped.

The source change, and the measured result (fast_judge, confirmed by compile_and_diff):
- tail: the re-set base local read as the symbol, `((Rec *)&tbl)->f = ...`: 300 -> 270 (registers fixed).
- loop: the cursor written as the index, `tbl[i].ptr = (s32 *)(buf + i * 32);` (or `(s32 *)buf + i * 8`), no
  cursor and no fence: 270 -> 0. Alone (without the tail edit) it scores 30. GCC's loop pass makes the reduced
  pointer itself and places its start after the hoisted invariants; a user cursor is set where the C sets it.

Failed experiments: moving `p = buf` before or after the base/counter initialisations (475/505); a pointer
walk over the table too (`v++`, 1385).

Controlled vs one function: one function. decomp-repair `symbol_cursor_counter_index` emits both edits as one
child (0 from the saved best), plus each edit alone.
