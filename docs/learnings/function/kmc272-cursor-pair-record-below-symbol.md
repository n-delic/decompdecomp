---
title: two cursors from SYM and SYM-2 with a signed end test are a counted loop over a record declared at SYM-2; a guarded for (;;) spin is while (C)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 24-instruction N64 slot release in a racing game. It searches eight 12-byte
records for an `s16` id. On a hit it waits for the record's `u8` flag to be set, then clears the id to -1 and the flag
to 0. The target has two pointers, `$v1` = the flag's symbol (0x800E46F2) and `$a1 = $v1 - 2` (the id), both stepped by
0xC. The loop exit is `slt $v0, $v1, $a2` with `$a2 = $v1 + 0x60`. The wait is `move $v0, $zero; .L: beqz $v0, .L; nop`,
followed by an unreachable copy of the id store before the join. The project's profile; no profile change.

The source change, and the measured result before and after (the app's judge, fast_judge and compile_and_diff):
- 730 -> 330: m2c's `if (*(u8 *)v1 == 0) { for (;;) { } }` is `while (*(u8 *)v1 == 0) { }`. The loop pass hoists
  the load out of the empty loop and cse2 swaps in the value the guard just tested (0), which gives the spin on
  `$v0` and keeps the tail copy. decomp-repair rule `guarded_forever_spin_while` (#4215) makes this edit.
- 330 -> 0: the cursor walk becomes the counted loop it came from, over a record declared at the *lower* cursor's
  address: `typedef struct { s16 id; u8 flag; u8 pad[9]; } Rec0; extern Rec0 D_800E46F0[];` and
  `for (i = 0; i < 8; i++) { if (D_800E46F0[i].id == arg0) { while (D_800E46F0[i].flag == 0) { } D_800E46F0[i].id
  = -1; D_800E46F0[i].flag = 0; return; } }`. The `slt` on a pointer and a bound of `$v1 + 0x60` come from loop.c
  eliminating the signed biv `i < 8`. The two pointers are its reduced givs, initialised after the hoisted
  movables (the parameter's extension and `-1` come first in the target, and they come after user-initialised
  pointers). The judge links the address name `D_800E46F0` even though the project has no symbol there. On the
  repair list as 1797919417-4483.

Failed experiments that would otherwise be repeated (all under the same profile):
- Pointer walk (any init order, `do`/`for (;;)`, typed `u8 *`/`s16 *` pointers, unsigned compare): 330-540. User
  pointer inits sit before the movables, and an unsigned compare gives `sltu`.
- A record array at the higher symbol with the id at member offset -2 (`((s16 *)&D[i])[-1]`, `D[i - 1].tail`,
  `*(s16 *)((u8 *)D + i * 12 - 2)`): 740-1505. The `(const (plus SYM -2))` address is a loop-invariant that loop.c
  moves into a register before the giv inits, so the lower pointer is built first and the higher one is derived
  from it by cse2: the reverse of the target. The id store before the flag store, or the other way round, swaps
  which giv is reduced first (givs are reduced in reverse order of recording).
- The record typed at SYM-2 by a cast, `((Rec0 *)(D_800E46F2 - 2))[i]`: 920-930 (cse shares one row address,
  one giv).
- A per-iteration pointer `r = &D[i]` for the flag with the id through `D[i]`: 110. The order is right, but the
  hoisted symbol register is copied into the giv (`move $v1, $v0`), because local-alloc gives it `$v0` first.

What is controlled evidence and what is one function: one function. The two steps were each judged alone and
together in the app. The giv-order and hoisted-constant explanations are from the `-dL` loop dumps (`passes.py`), not
from reading loop.c.
