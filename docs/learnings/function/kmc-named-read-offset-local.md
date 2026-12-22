---
title: "KMC 2.7.2 save-slot loader: a named read-offset local keeps lw %lo(sym+K), body order for giv priority, (x*0x23)<<8"
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 288-instruction N64 racing-game save-slot loader (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile). It clamps the slot to 0..3 and copies the slot to the other three slots when they differ (`compareBytes`, a
0x590-byte struct copy, `markSaveRange`). It reads two s8 bytes clamped against s16 limit globals, copies a run of menu
bytes, and then a nested 16x5 loop and a 5-iteration loop of name records. Each record is a `copyString` of the name
plus an s32 value read at `buf + 0x3C + off + slot*0x2300`. The saved best was the permuter's m2c-shaped 3139.

The source change, and the measured result before and after (scores, the judge used):

All scores are from `fast_judge` (the app's judge).
- prove_chain over every family with `--max-judged 0`: 1722.
- Drop m2c's `(s8)` cast on the first clamp's s16 limit: 1422. Write both clamps the same way, de-merging the second: 887.
- Typed nested for-loops (`Rec D[16][5]`, `((Slot *)buf)[slot].recs[i][j].name`) with a byte-offset local
  `off = i * 0x50 + j * 0x10`: 1103. Then the read through a named sum `pos = off + slot * 0x2300;
  *(s32 *)(buf + 0x3C + pos)`: 533. Written inline, `(char *)sym + K + (a + b)` forces the symbol into a pseudo that
  is hoisted and spilled. The named sum keeps the target's `lui; addu; lw %lo(sym+K)`.
- Clamp spelled `x = (s8)*p; if (L < x) x = L; G = x; v = x; if (v < -L) v = -L; G = v;`: 505. Combine leaves
  `(use (reg))` pseudos for the folded sign-extensions, and with this spelling the frame comes out at the target's 0x60.
- `base = (slot * 0x23) << 8` instead of `slot * 0x2300`: 355. The multiply form copies its result into the user
  variable through an extra pseudo. decomp-repair rule `hex_product_byte_shift_split`.
- Inner-loop body with copyString first, then `off`, then `pos`: 105. In the last loop, `off` first, then copyString,
  then `pos`: 0. The statement order decides global.c's priority among the inner-loop givs. loop.c then moves the
  slot-offset chain out of the outer loop (a register already moved from an inner loop doubles its insn_count). It
  leaves the final `<< 8` in the outer loop as "not desirable", giving the target's spill of `slot*0x23` at 0x34($sp).

Failed experiments that would otherwise be repeated:

- A `char b[0x590]` struct for the copy took the unaligned-copy path (3043). `s32 w[0x164]` gives the word loop.
- Without a `first = buf + 0x10` base pointer for the copy loop, the score rose. The parameter is plain `s32`.

What is controlled evidence and what is one function:

One function. The shift spelling is a rule now. The repair list has a request for the named read-offset local,
the body statement order and the clamp spelling.
