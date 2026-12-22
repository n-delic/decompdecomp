---
title: A table read hoisted above two stores to other global arrays stays below them when it is addressed off a stored array's symbol (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 54-instruction N64 sound-slot setter, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It stores two floats to
two global arrays indexed by an `s16` slot (`D_A[i] = (f32)(a & 0x7FFF); D_C[i] = G;`), then tests a byte of a
712-byte record in a third table (`if (D_B[i].f0 != 0)`), steps a counter up or down, and stores a last float.
The target converts the float first (`andi; mtc1; nop; cvt.s.w` right after the `lwc1` of `G`), then computes
`i * 712`, does both stores, and only then loads the byte (`swc1 ..%lo(D_C)($at); lui $at, %hi(D_B); addu; lb
..%lo(D_B)($at); beqz`). Every spelling we had put the `lb` and its product before the conversion and the stores.

The source change, and the measured result before and after (scores, the judge used):

- The byte read addressed off a stored array's symbol, the same address:
  `((s8 (*)[712])((u8 *)D_A + (0xB - 0xA)))[i][0]` (off the first store's symbol) or off the second store's:
  550 -> 0 (`fast_judge.py`; the app's `compile_and_diff` confirmed the match, linked bytes identical).
- The saved best (565) also shared one `t` local between both arms (`lw $a0` where the target has `lw $v0` in the
  else arm); with the arms written without it (`D[i] += 2` / `D[i] -= 2`, or the library's
  `arm_private_rename`) the read rewrite gives 0, alone 15.
- The unused `u8 frame[8];` the earlier best carried is needed: the target has an 8-byte frame it never uses
  (without it 360).

Why: sched.c `true_dependence` -> `memrefs_conflict_p`. For two `(plus reg symbol_ref)` addresses whose registers
and symbols differ it falls through to `find_symbolic_term` and returns whether the two symbols are equal; different
symbols are distinct objects, so the load has no dependence on either store and the first scheduler (scheduling
backwards by priority) lifts it and its index product above the stores. When the read's address names the stored
array's symbol, `find_symbolic_term` gives the same symbol for both, the load depends on the store, and the store's
conversion chain gets the higher priority, which is the target's order. The original's tables were most likely
members of one large record. decomp-repair rule `store_sibling_symbol_read` (#4196) writes the read this way,
guarded on the target's store-then-load sequence; `arm_private_rename` then gives 0 from the saved best.

Failed experiments that would otherwise be repeated:

- The byte table as a struct array, `s8 [][712]`, a flat `s8 []` with `[i * 712]`: 550 each (the same code).
- `volatile` on the byte table alone 690, on the two stored arrays alone 1660, on both 1875 (volatile also changes
  the conversions' shape).
- Basing only the first store's array off the byte table's symbol 800, only the second's 700; both stores off it 0
  (the dependence must cover the store the load follows).

What is controlled evidence and what is one function:

One function, judged exactly. The compiler fact (different base symbols never conflict in sched.c's alias test,
so a load moves above such stores) is read from the GCC 2.7.2 source the KMC build is reconstructed from; that SN's
2.7.2 builds do the same, and that a shared-symbol spelling is what the original had, are hypotheses.
