---
title: IDO -O1 board scorer: a folded `if (0 < 0xA)`, byte register counters and stack bytes in slot order (363 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 411-instruction N64 function that scores a falling-block piece's place on the board (IDO 5.3 `-O1 -mips1 -G 0`).
The saved best (363) had the body right but the frame `-0x50` against the target's `-0x40`, four address-taken bytes
at `0x38..0x3B` instead of `0x34..0x37`, and two instructions missing, `slti $at, $s1, 0xa; beqz $at`. Many sessions
worked on the four bytes and the `u8 sp[4]` array (sizes, order, pads, one packed local). The array was right; the
excess was in the `register` locals above them.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's `judge-worker`), the last one confirmed by `compile_and_diff` (matched,
411 instructions, linked bytes identical).
1. m2c's folded first test of a counted loop, `i = 0; sp[k] = 1; if (0 < 0xA) {`, on the counter again,
   `if (i < 0xA) {`: 363 -> 43. The two instructions are back, and the clear is scheduled above the store.
2. The four `register s32` counters and flags that hold bytes as `register u8`, their `& 0xFF` masks dropped:
   43 -> 39 (alone 363 -> 359). The frame is `-0x40`: the homes are `s8`, four `u8` and an `s16`, 8 bytes, not 20.
3. The address-taken bytes declared in descending `spXX` order (`sp37, sp36, sp35, sp34`): 39 -> 0.

Steps 2 and 3 without step 1 stop at 320.

Decomp-repair: step 1 is the JSON rule `literal_guard_counter_test`; step 2 is `ido_register_byte_home_narrow`; step 3 is
`ido_sp_declaration_order`. Each step improves, so a greedy chain reaches 0 with a library that has all three.

Failed experiments that would otherwise be repeated:

- The counters retyped `register u8` with the `& 0xFF` masks kept: 4227 (each step is masked twice).
- `if (arg1 == i)` for m2c's `if (i == arg1)` once the counter is a `u8`: 10 worse (the `bne` operands swap).
- From earlier sessions: the four bytes as `s32` 7694; the array first 707 or 1127; `sp[8]` 1127, other sizes no better;
  an `s32` pad 1127; one `blk[4]` for the four bytes 10568.

What is controlled evidence and what is one function:

All of it is one function. That a home follows its local's declared width, `register` or not, agrees with
`ido-flood-fill-byte-register-frame.md` and `ido-list-builder-byte-counters-record-index.md`. When only stack rows
remain and the frame is too large, count the declared widths of the `register` locals before touching the stack ones.
