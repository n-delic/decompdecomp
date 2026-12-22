---
title: A centre constant the target keeps in a saved register in two loops is one s16 local, and a record address held across a call is a slot pointer plus a record pointer
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 223-instruction N64 menu drawer (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). One arm walks a zero-terminated row
of a `char *T[][6]` string table at the current page and draws each string centred
(`applyValueByMode(getCenteredTextX(s, 0xA5), y, s)`); the other draws two headers, then loops over save records at
`saveSlotBuffers + 0x5A0 + slot * 0x2300 + index * 0x5DC`, name at `+2`, with a colour call
(`f(sel == idx ? 0x13 : 1)`) before each draw. The target:

- loop 1: `lui $s2, 0xA5` in the preheader and `sra $a1, $s2, 16` in the call's delay slot each pass (m2c drafts it
  `0xA50000 >> 0x10`);
- loop 2: `addiu $s5, $zero, 0xA5` in the preheader after the table's address, `addu $a1, $s5, $zero` at both calls;
  the calls outside the loops pass `addiu $a1, $zero, 0xA5`;
- the record address accumulated in `$s0` before the colour call (`slot * 0x2300`, `+ base`, then `+ index * 0x5DC` in
  the `jal`'s delay slot) and `addiu $s0, $s0, 0x2` after it.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed by `compile_and_diff`). Saved best (m2c, searched) 3073.

1. Clean typed rewrite from the target: string tables as `char *T[][6]`, `{ char *title; char *subtitle; } D[]`,
   save records as `SaveSlot { SaveRecord records[5]; pad }`, the walk as `for (i = 0; T[gMenuPage][i] != 0; i++)`,
   the select as a ternary: 2206 (the ternary and m2c's `(-(a == b) & 0x13) | 1` compile alike).
2. The record name computed before the colour call: 2091.
3. One `s16 x;` with `x = 0xA5;` as the first statement, passed as `x` at the calls inside both loops only: 1170.
   With everything else matched: m2c's literals 1081, `x` in loop 1 only 781, in loop 2 only 300, at one of loop 2's
   two calls 520, at every call (outside the loops too) 678, both loops 0.
4. `slot = &((SaveSlot *) (saveSlotBuffers + 0x5A0))[menuCursorIndex]; rec = &slot->records[D_800E21C0[idx]];` before
   the colour call and `rec->name` at the uses after it: 0. One `rec = &...[mc].records[idx]` 955,
   `rec = ...[mc].records; rec += idx;` 340. In bytes the same: m2c's one expression 955, two statements on one
   variable 340, the outer sum in a pointer of its own 0.

Why step 3 works (hypothesis, not traced in the dumps): calls.c copies an argument whose cost is above 2 into a
pseudo at -O2; a plain constant goes straight to `$a1`, the sign extension of an `s16` variable gets a pseudo inside
the loop, loop.c moves it to the preheader after the movables met before it in the body, and cse2 folds the moved
extension of the known `x = 0xA5` into `lui 0xA5 << 16` with a per-call `sra` (loop 1) or `li 0xA5` (loop 2).
Outside a loop cse folds it back to the immediate.

Failed experiments that would otherwise be repeated:

- `s32 cx = 0xA5;` set before loop 2: 1510 (the `li` lands in the `blez` delay slot, ahead of the table address).
- A `static inline` draw helper taking the constant as a parameter: no change (constant-propagated).
- Every spelling of the record address in one expression (struct subscripts, byte sums in any order) compiled
  identically: the split into statements is what changes it.

What is controlled evidence and what is one function:

One function. Step 4 is decomp-repair rule `member_address_record_pointers_before_call` (#4392, byte form #4395).
Step 3 and m2c's byte-offset cursor loop as the typed `for` (705 -> 0 with everything else matched; the library
stalls at 280) are on the repair list (1797948764-7fac, 1797949042-f4f3).
