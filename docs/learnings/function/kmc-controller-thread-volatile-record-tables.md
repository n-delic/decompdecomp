---
title: KMC GCC 2.7.2 controller thread, volatile record tables and m2c's cursors folded into one counter
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 284-instruction N64 controller thread (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the game's default profile): it
creates two message queues, calls osContInit, fills a four-entry controller map in a loop, then loops forever on
osGetTime / osRecvMesg / osContStartQuery / osContGetQuery / osContStartReadData / osContGetReadData. Three counted loops
of four over libultra's `OSContStatus` (stride 4, `.errno` at +3), `OSContPad` (stride 6, `.errno` at +4), a table of
two-byte records and a signed byte map. The saved best (4540) was m2c's shape: a goto loop and separate user cursors
beside the counter (`off4 += 4`, `off6 += 6`, `a3 += 2`, `volatile char *p += 2`).

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge (`fast_judge.py`, confirmed by `compile_and_diff`).
- A clean rewrite: one counter `i`, typed externs at the symbols the target's `%lo` names (`OSContStatus D_80022D28[4]`,
  `OSContPad D_8001E5E8[4]`, `struct { u8 a; u8 b; } D_8014158A[4]`), plain `for` loops: 6275. loop.c then makes the
  target's cursors itself (4i, 2i, the `.b` pointer, 6i).
- The signed byte map read `lbu; sll 24; sra 24` (never `lb`): `extern volatile s8 D_8016D17E[4];` (combine leaves a
  volatile load unextended). The library has it (`byte_extern_sign_extend_volatile`, 6275 -> 2825).
- `sb $a3, 0x1($v1); lbu $v0, 0x1($v1); ...; sb $v0, %lo(D_8014158A)($at)`: a chained `G[i].a = G[i].b = 0x46;` on a
  volatile table. A plain declaration lets cse forward the constant to both stores. The new rule
  `record_array_store_readback_volatile` (decomp-repair #4534) declares it volatile: 2825 -> 870.
- The event message's value stored through the pointer it passes (`lui $a2; addiu $a2; li $v0, 5; jal; sh $v0, 0($a2)`):
  `s16 *p = &G; *p = 5; osSetEventMesg(5, &q, p);` (`address_indexed_global`, 870 -> 510).
- An empty delay loop `addiu $s0, 3` then `addiu -1; bgez; addiu -1`: `i = 3; do { } while (--i >= 0);` (`while` gives
  `li 2`; the library's `loop_weight_scope` finds an equivalent, 510 -> 210), and the query loop's arms in the target's
  order (`else_single_arm_swap`, 210 -> 0).
- From the clean rewrite, prove_chain reaches 0 in those five steps with the new rule. From m2c's cursor shape it only
  creeps 4540 -> 1570 (uncapped): folding the cursors is on the repair list (1797962099-ecdf).

Failed experiments that would otherwise be repeated:

- `i++` in each arm of the map loop's `if`/`else` (two biv increments halve loop.c's giv benefit, so `G[i]` stays
  `lui $at; addu $at, $s0`): it does that, but before the tables were volatile it also left the `.b` address unreduced
  (`benefit 4 - 2 * add_cost = 0`, "not worth while" in `-dL`): 955. With the tables volatile, one `i++` is exact (hypothesis:
  loop.c does not reduce the volatile stores' addresses; not traced).
- `G[i].b = 0x46; G[i].a = G[i].b;` as two statements: 1500 (the `.b` address goes into the addressing mode instead of a
  register giv). `(&G[i].b)[0] = ...`: 600 (the `+1` lands in the reduced pointer's start, `%lo(G+1)`).
- A volatile cast in the body instead of the declaration (`*(volatile u8 *) &G[i].b`, or the whole array cast): 1200 and
  1520.
- `D_80134848 = 5; osSetEventMesg(5, &q, &D_80134848);`: 360 (a second `lui $at; sh`).

What is controlled evidence and what is one function:

One function. Each edit was judged alone and together against the exact source (volatile map 3715 without, volatile
record table 1955 without, `while` delay loop 300, direct event store 360). The giv benefit arithmetic is read from
loop.c (`strength_reduce`, `combine_givs`) and the `-dL` dump, not from a controlled test.
