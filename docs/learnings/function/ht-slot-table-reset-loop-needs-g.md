---
title: A slot-table reset loop (zeroVec3 per record, three word clears) is a typed for loop under -g
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 94-instruction N64 reset routine: a 25-entry loop calling `zeroVec3` on a 0x18-byte record and clearing three words
after it with `lui $at; addu $at, $at, $s0; sw $zero`, then a run of global clears, four more `zeroVec3` calls and a
4-iteration loop. Compiler `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the project default has no `-g`).

The saved best used a stepped `u8 *` cursor and a byte offset over separately named symbols in a `do/while`: 1530
without `-g`, 270 with it (app judge and `fast_judge`). The source that matches is `for (i = 0; i < 25; i++)` over
`extern Slot T[]` with `typedef struct { f32 pos[3]; s32 a; s32 b; s32 c; } Slot;`, `zeroVec3(T[i].pos); T[i].a = 0;
T[i].b = 0; T[i].c = 0;`: 0.

`prove_chain.py --families all --flags '... -O2 -g'` reaches 0 from the saved best too (`update_run_scope`, then
`cfg_integer_lifetimes`), so only the profile was missing: try `-g` before editing a loop like this.

Failed: the same `for` loop with the four symbols kept separate and `i * 0x18` offsets (2774, strength-reduced into
four pointers). Verified on one function.
