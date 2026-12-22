---
title: KMC 2.7.2 record loop over split member symbols, with a decrement folded into its test
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu carousel's update (125 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) loops over 16
records of 0x40 bytes: an `s16` object index at +0, `f32 pos[3]` at +4, `f32 basis[9]` at +0x10, `s32 state` at
+0x34, `s32 timer` at +0x38. The disassembly names each member as its own symbol (`D_base`, `D_base+4`, ...), and the
target mixes two address forms: `lui $at, %hi(D_base+K); addu $at, $at, $s1; lw %lo(D_base+K)($at)` (an
array-of-records subscript, the byte offset `i * 0x40` a strength-reduced giv) and saved registers stepped by 0x40
(`$s2 = &D[0].state`, `$s4 = &D[0].pos`, `$s5 = &D[0]`), which loop.c made from the same subscripts. m2c draws those
givs as separate pointer cursors and the members as `*(&D_X + off)` reads of separate symbols (8709); the saved best
(4648) kept the cursors.

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge (`fast_judge.py`), confirmed by `compile_and_diff`.
1. One `typedef struct { s16 index; s16 pad; f32 pos[3]; f32 basis[9]; s32 state; s32 timer; s32 pad3C; } Entry;`,
   `extern Entry D_base[16];`, every access `D_base[i].member`, the counter the only loop variable, typed prototypes
   for the callees (`void rotateVectorPair(f32, void *)`; a K&R `s32 rotateVectorPair();` promotes the angle to
   double): 4648 -> 2971. All of loop.c's givs (the stepped registers and the `lui/addu` forms alike) come back by
   themselves from the plain subscripts.
2. m2c's `t = D[i].timer - 1; D[i].pos[0] += 6.0f; D[i].timer = t; if (t == 0)` written as
   `D[i].pos[0] += 6.0f; if (--D[i].timer == 0)`: 2971 -> 210.
3. The inner `if (i != G) state = 0; else state = 3;` the other way round (`if (i == G) state = 3; else state = 0;`),
   so the target's `bnel` with the zero store in its slot comes out instead of `beql`: 210 -> 0.
Written straight from the target as a `for` loop with all three, it was exact on the second compile.

Failed experiments that would otherwise be repeated:

- Record subscripts with m2c's decrement temporaries kept: 2971 (the temporary sets the order of the load and the
  float store). `do/while` instead of `for` made no difference (210 both).
- The library from the saved best: `prove_chain --families all` stalls at 2738 (asm_symbol_access_type,
  shared_store_constant, local_weight_ladder). `symbol_record_loop` does the record rewrite only when every use of the
  offset is `*(T *)(SYM + off)` on an `extern char SYM[]`: the `(u8 *)` casts, the address uses passed to calls and the
  lockstep cursors all make it propose nothing (repair request 1797961644-493b). The decrement fold is the
  decomp-repair rule `hoisted_decrement_test_fold` (#4525); the polarity is `branch_orientation`.

What is controlled evidence and what is one function:

One function. The chain (record form 2971, rule child 210, branch_orientation 0) was reproduced with the library's
own children, so each step is measured, not inferred.
