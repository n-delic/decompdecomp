---
title: a masked field local tested against constants is s8, and a byte argument is (u8)(n + 1), not (n + 1) & 0xFF (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 77-instruction N64 actor frame chooser (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`). It reads a word at `+0x2C`, takes
`a = (w >> 8) & 0xF` and `b = w & 0xF`, clears a field and calls a flag setter in two guard arms, then `if (b == 1)` reads a
signed byte from a 0x8B4-stride table and calls a frame setter with that byte plus one, and `if (b == 2)` calls both
setters. Three things in the target that a word-typed draft never gives:

* `andi $a1, $v1, 0xf` for `b`, then `addu $a2, $a1, $zero` in the first branch's delay slot and `addu $v1, $a2, $zero`
  before the `== 2` test: the value is kept in two more registers;
* `addu $a1, $v1, $zero; addiu $v1, $v1, 1; slt ...` and later `addiu $a1, $a1, 1; andi $a1, $a1, 0xff`: the byte plus one
  computed twice;
* a frame of 0x20 where the draft gets 0x18 (8 bytes nothing reads).

The source change, and the measured result before and after (standalone judge, equal to the app's score):

| edit | score |
| --- | --- |
| clean rewrite from the target, `s32 b`, `s32 n`, `(n + 1) & 0xFF` | 1406 |
| `s8 n` only, or `(u8) (n + 1)` only | 1406 |
| `s8 n` and `(u8) (n + 1)` together (frame 0x20, `n + 1` twice) | 1190 |
| `s8 b` alone (on 1406) | 411 |
| all three | 0 |
| `u8 b` or `u16 b` instead of `s8 b` | 1460 |
| `s16 b` | 0 (same code as `s8`) |

The cast narrows the sum to a QImode add (convert.c shortens a `PLUS_EXPR` converted to a narrower type), which cse cannot
share with the SImode `n + 1` of the comparison, so both adds stay; the narrowed value's leftover pseudo takes the
8-byte slot (hypothesis for the slot: not traced in the dumps). `& 0xFF` keeps one SImode sum, and with `s32 n` the
QImode add folds away. The signed byte local is a mode change cse and combine leave alone, which is where the copies of
`b` come from; the unsigned widths add zero extensions instead.

Library: `masked_local_signed_narrow` (decomp-repair #4248, a JSON rule) offers `s8` for a word local set once from a mask
up to 0x7F and tested with `==`; `masked_local_narrow` offers only `u8`/`u16`. `call_argument_width_prototype` (or
`call_argument_width_cast`) gives the argument width. From the clean rewrite the chain is rule (411) then
`call_argument_width_prototype` (0); from the saved m2c-shaped best, with both edits in, `argument_slot_drop`,
`goto_nested_run_copy` and `byte_table_signedness` reach 0.

Failed experiments that would otherwise be repeated:

* An inlined helper for the `b == 1` / `b == 2` tail (static, `inline`, judged at `-O2` and `-O3`): 1406, no change; the
  -O3 profile the app kept as closer (999) is not the function's.
* Reading the fields from memory at each use, or as bit-fields of a struct: 1571, 2581.
* Two reads of the table byte (`D[a * 0x8B4]` in the test and the call): cse merges them, 1406.
* `&&` for m2c's `(playerCount == 1) & (a != 0)`: worse (2451 with memory reads).
* The saved best's `s32 var_a1_arm; var_a1_arm = 1; goto block_10;` left `var_a1` unset on that path (an autopilot
  artefact): written back as `var_a1 = 1;` it was 1374 against 1524.

What is controlled evidence and what is one function:

One function. The scores are the app's standalone judge on this function; the convert.c and cse explanation is read from
the compiler's behaviour here, not from controlled toy programs.
