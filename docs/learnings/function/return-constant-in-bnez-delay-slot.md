---
title: return constant in bnez delay slot
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-06
---

A 174-instruction menu-scroll handler (two object pointers, a table of per-slot speeds and a table of per-slot
bounds, float compares against zero) built with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The function's saved
profile lacked `-g`; the match needed it.

Source changes, in the order they closed the gap (m2c draft 3503, 3637 once the callee name was current):
- The first arm (`if (call(arg1) & 0xFF)`) ended `negate both axes; return 0;` in the draft. The target reads
  `lw $v0,0xC($s0); bnez $v0,end; addiu $v0,$zero,1`: the delay slot sets `$v0 = 1` taken or not, so the arm returns 1.
  `return 0` -> `return 1` was worth 100 on its own (judged 100 with it reverted, 0 with it).
- One symbol plus offsets (`(u8 *)&sym + 0xBC + i * 0x10`, `+ 0x1B4 + i * 0x1C`) makes cse keep the base in a saved
  register; the target forms `lui $at,%hi(sym+K); addu $at,$at,idx` per access. Declaring one extern array per table
  (`R16 D_80122DB0[]`, `R1C D_80122EA8[]`, indexed) gave 2186 -> 335.
- m2c's `goto block_23` into a shared store was written as the store inline in each of the two arms, the first inside
  `if (a < 0.0f) { store } else { return 0; }` (350 -> 0). The `goto` spelling and `if (...) goto store; return 0;`
  both compile with the conditional branch dropped to a bare `j` (350).
- A comparison written `row->lo < x` loads `row->lo` first; the target loads `x` first, so write `x > row->lo` (375 -> 350).

Failed experiments: `return 0` after the negation with `return t` of the tested word (the compiler constant-folds it
and emits `move $v0,$zero` where the target has none).

Controlled evidence: reverting the goto step is recovered by `goto_paths_written_out` (350 -> 0). Reverting the return
constant is not recovered by any library family (prove_chain, all families, 800 judged: stays 100); the new
`return_constant_swap` family (decomp-repair) proposes the other constant a function returns elsewhere. The per-array
extern split is not found by any family (a chain from the m2c draft stalls at 1155).
