---
title: IDO -O2 volatile loop global keeps hoisted address register in exit-block store
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function and compiler

- Project: `aero-fighters-assaul` (N64), `allocFromImgBlocks` (79 instructions).
- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Symptom: After rewriting the corrupted 470 saved best cleanly using `gImgMemBlockTable[gImgMemBlockIdx]` (`MemBlockRange { u32 start; u32 end; }`) and `s32 addr` / `u32 newCur`, every instruction in the prologue and loop matched (`score 300`, 0 register diffs) except one store in the loop's early-return block:
  - Target: `sw $a0, 0($s2)` (reusing the loop-hoisted `$s2 = &gHeapCurPtr`)
  - Candidate: `lui $at, %hi(gHeapCurPtr); sw $a0, %lo(gHeapCurPtr)($at)`

## Source change and measured results

Measured with `fast_judge.py` and confirmed byte-identical in the live app (`compile_and_diff`, rev `d1d12878b65e88b1e186`):

1. Clean rewrite with `extern s32 gHeapCurPtr;` and `s32 addr`: **470 -> 300**.
2. Declare `extern volatile s32 gHeapCurPtr;`: **300 -> 0** (exact match).

Hypothesis (not confirmed in IDO source): under IDO 7.1 `-O2`, a non-volatile global store in a loop exit block is emitted as a direct symbol store (`sw $a0, gHeapCurPtr`, expanded by `as1` to `lui $at; sw %lo($at)`), whereas declaring the scalar `volatile` keeps uopt's loop-hoisted address register `$s2` live for the exit-block store as well.

## Failed experiments

- `extern u32 gHeapCurPtr[];` (`gHeapCurPtr[0]`): 300 (same `lui $at; sw %lo($at)`).
- `extern u32 gHeapCurPtr;`: 305 (also flipped `addu` operand order).
- `typedef struct { u32 cur; } HeapState; extern HeapState gHeapCurPtr;`: 305.
- `(*(s32 *)&gHeapCurPtr)` or `extern u8 gHeapCurPtr[];`: 300 (identical instructions).
- `do { ... } while (1);`: 300 (identical instructions).
- Local pointer `s32 *cur = &gHeapCurPtr;`: 2937.
- Swapping `gHeapOverflowBytes += size;` before `gHeapCurPtr = newCur;`: 450.
- `break;` out of loop / `if (newCur > ...) { ... } else { ... }`: 2020.

## Automation and scope

- Controlled evidence: single-function observation on `allocFromImgBlocks` (IDO 7.1 `-O2`).
- `decomp-repair` `extern_volatile_global` (`src/modules/statement_shape_repairs.rs`) previously only triggered on compared globals; widened in `RetroReversing/decomp-repair#3788` to also emit `extern volatile` for `extern` integer scalars read and written across a loop (3+ mentions with >= 1 assignment), which reproduces `300 -> 0` directly from the clean candidate.
