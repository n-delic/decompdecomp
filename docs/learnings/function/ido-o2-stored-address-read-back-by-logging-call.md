---
title: IDO -O2 setter whose stored address is read back by the next call, and one constant register for a test and a store
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction cartridge-handle setter in an N64 puzzle game. It returns early when the handle's base address is already set,
else fills the record, clears its transfer part, links it, stores its address to a global `P` and calls a logging routine. The
project's default is `-O1 -mips1`; this function is `-O2 -mips2`. The target shows it at once: the loaded word is used
with no load-delay `nop`, the return's slot is filled with `sw $ra`, and the record's base sits in caller-saved `$a2`, rebuilt
(`lui $a2, %hi(H)`) after each call.

The tail builds the global's address in a register, before the record's:

```
lui   $v0, %hi(P); lui $a2, %hi(H); addiu $a1, $a2, %lo(H)
addiu $v0, $v0, %lo(P); lui $a0, %hi(S); sw $a1, 0x0($v0); jal log
```

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, the app's judge, then recorded as 0 in the app. From the best kept under `-O2 -mips2` (65):

| edit | score |
| :-- | --: |
| `log(S, &H)` -> `log(S, P)` after `P = &H;` | 80 |
| `t = H.base; if (t == K)` -> `if (H.base == K)` | 105 |
| both | 0 |

decomp-repair rule `stored_address_argument_readback` (#4159) offers both as one child. IDO passes the address it still holds, so no
load of `P` shows; what shows is that `P`, now named twice, gets its address in a register of its own.

From the best tuned under `-O1` (1617 there, 3785 under `-O2`), all these edits together give 0:

- the `register` pointer local that names the record written as the record itself: alone 3785 -> 1080, last 3200 -> 0;
- the base address stored second, where the target has it, and one statement per line;
- the logging call's missing second argument, `log(S)` -> `log(S, P)`: last 725 -> 0 (`log(S, &H)` stays at 585);
- the base address's literal: `0xA8000000` is unsigned, so `s32 field == 0xA8000000` and `field = 0xA8000000` hold two constants.
  A `u32` field, or `== (s32) 0xA8000000`, shares one register: last 165 -> 0 (rule `compared_stored_high_literal_signed`, #4159).

Failed experiments that would otherwise be repeated:

- `*(T **)(u32) &P = &H;`, the cast earlier attempts used to force `P`'s address into a register, builds it after `H`'s (65) and is not needed.
- `P` declared `volatile`: 365 with the read-back, 105 without.
- Casting the literal only in the store, or the field to `(u32)` in the test: still 165.
- `register` locals and constants held in locals under `-O1` (earlier attempts): never below 1617.

What is controlled evidence and what is one function:

Every score is of this one function. That IDO keys the address's register on the number of times the global is named is a hypothesis
from these scores, not read in the compiler's source.
