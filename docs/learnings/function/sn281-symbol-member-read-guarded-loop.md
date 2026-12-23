---
title: Member read at a symbol offset, a for loop and merged arms (SN GCC 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-23
---

A 157-instruction N64 score-record function (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float
-mfp64`): a guarded loop over records reached through a pointer at offset 0xC8 of a byte-array symbol. The saved best
(110) lacked only `move $s5, $v1`: the target loads through `$v1` (`lui; addiu; lw 0xC8($v1)`) and then copies the
address into a saved register for the loop.

Three source changes, each worse alone, exact together (judged with the app's judge):

1. `*(void **)((s8 *)base + 0xC8)`, `base = SYM;`, written as `((struct { char pad[0xC8]; void *p; } *)SYM)->p`: 888.
2. Then `if (E != 0) { do { ..; i += 1; } while (i < (u32) E); }` written as `for (; i < (u32) E; i++)`: 501 (230 without 1).
3. Then `if (a) { found = 1; } else if (b) { found = 1; }` written `if ((a) || (b))`: 0 (395 alone).

Failed: the member read through a local struct pointer holding the symbol (515); `((void **)SYM)[0x32]` and
`((struct X **)SYM)[0x32]->m` (1661, the offset folds into `%lo(SYM+0xC8)`). A struct member read, a cast of the
symbol to a record pointer, or an `extern struct X *SYM[]` indexed and read through a member all matched.

One function, matched; the three rewrites are decomp-repair rules `symbol_offset_pointer_member_read`,
`guarded_unsigned_do_member_bound_for` and `symbol_member_bound_loop_merged_arms` (decomp-repair #5239).
