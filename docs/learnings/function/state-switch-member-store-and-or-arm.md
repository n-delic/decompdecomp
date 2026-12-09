---
title: A member store through the global and a joined || test finish a 702-instruction state switch
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 702-instruction N64 player-state function in an overlay linked without its KSEG0 bit: a 25-entry jump table and a
literal pool at 0x00215710..0x002157A3 read as raw `lui $at, 0x21` pairs, a float-to-`u32` conversion stored into a
halfword of the player record, and one arm picking a sound with a nested float test. Flags as above (the function's
own; no profile change).

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`), saved best 2090 -> 0 (byte-identical). Local rows counted with `fast_judge.py`, leaving out
the raw-pool rendering rows (`lui $at, 0x21` against `%hi(D_00215710)`), which the app also prints but which do not
change the linked bytes.
1. The switch's case values were numbered in ROM order; read from the jump table (`read` the ROM at the table's
   address: ROM = vram + 0x1BEFBE0 here) they are 0,1,2,7,9,4,11,12,5,16,3,15,14,13,6,10,22,24,23 with 8 and 17..21
   default. The app reports this only as "your data for D_00215718 differs".
2. Raw pool reads as literals (`-90.0f`, `300.0f`, `200.0` double, `422500.0f`, `60.0f`, `180.0f`, `360.0f`), and the
   hand-written `x < 2^31 ? (s32)x : (s32)(x - 2^31) | 0x80000000` as `(u32)g`; the pool's two 360s and two 60s are
   separate words, the compiler does not merge them. Dropped a store the target lacks (`p->f20 = 0`). 28 -> 22 rows.
3. A pointer local shared by the whole function (`p8007AFF8`) given a block of its own per use: 22 -> 15.
4. One `u8` flag `x` (`x = D[3] != 0` then gives `sltu v0; move s0, v0`), and one `s32 s` shared by the first switch's
   `func(1)` result and case 2's saved `(u16)p->f20` (both in `$s0`, lifetimes disjoint): 15 -> 12.
5. `g = p->f84; g += 180.0f;` for `g = p->f84 + 180.0f` (the load ties to the sum's register): 12 -> 10
   (decomp-repair `compound_operand_split`).
6. `*(s16 *)((char *)p + 0x2C) = (u32)g;` (p a copy of the record global) as `D_8007AFF8->f2C = (u32)g;` with
   `s16 f2C` cut from the typedef's padding: 10 -> 4. expand_assignment evaluates the destination's address first, so
   the global's reload comes before the conversion's branches and cse makes it a copy of the held pointer; a member
   store (`MEM_IN_STRUCT_P`) does not depend on the call argument's scalar-global load, so sched1 puts the argument's
   `lw a0` first and the copy takes `$a1` (`move a1, a0` in the conversion's first delay slot, `sh v1, 0x2c(a1)` in
   the `jal` slot). decomp-repair `global_member_store`.
7. `if (r % 100 < 50) a = 0xD; else { f64 d = ..; if (fabs(d) < 200.0) a = 8; else a = 0xD; }` as
   `if (r % 100 < 50 || !(fabs(..) < 200.0)) a = 0xD; else a = 8;`: two jumps to one `a = 0xD` arm, both delay slots
   filled from their targets without annulling (`bc1t; li a0, 8; li a0, 0xD`), 4 -> 0. decomp-repair
   `else_block_dup_arm_or`.

Failed experiments that would otherwise be repeated:
- Step 6 halves alone: the raw store through the global (`*(s16 *)((char *)D_8007AFF8 + 0x2C)`), a block copy
  `Obj *q = p`, a `t = (u32)g` temp, the store inside the call's argument with a comma: all unchanged (10 rows);
  `p->f2C` with the typed member alone: 13 rows.
- Step 7 spellings: `else if (fabs(..) < 200.0)` chain, `&&` with the arms swapped, a ternary: 4-6 rows.
- `u16 x` for the whole function, `(u8)` / `& 0xFF` casts on the flag, a temp for it: no change.

What is controlled evidence and what is one function:
One function. Steps 6 and 7 are reproduced by the two library families from the saved states before them (judged
locally, the last child byte-identical to the app's match). The local judge and the room host still report the raw
pool as `.rdata+N ... has no address`; the app's linked-byte verdict is the match
(docs/learnings/finding/raw-pool-literals-unrelocated-overlay.md).
