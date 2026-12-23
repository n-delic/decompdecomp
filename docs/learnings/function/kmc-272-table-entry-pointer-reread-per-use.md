---
title: A pointer from a wide-stride table read again at each use is a typed record table (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 172-instruction N64 per-frame object update (a `switch` on a state word), KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads the same pointer from a 0x330-byte-stride table twice
(`lw $v1, %lo(T)($v1)`, then `lw $v0, %lo(T)($at)`); ours loaded it once into a local.

The source change, and the measured result before and after (scores, the judge used):

- Saved draft: 702 under this profile.
- `float_argument_prototype` (`f32` parameters for float bit patterns passed as `s32`): 380.
- `extern u8 T[];` and `o = *(void **)(T + i * 0x330);` become `extern struct { Obj *m0; char pad[0x32C]; } T[];`
  and `T[i].m0` at each of the two uses: 0 (`fast_judge`, then the app's judge). `extern void *T[][0xCC];` also gives 0.

Failed experiments that would otherwise be repeated:

- Assigning the local again before the second use: 810.
- Keeping `extern u8 T[]` and casting in the body (`&T[i * K]`, a struct-pointer or array-pointer cast): 805.
  The address is materialised with `lui`/`addiu` instead of `%lo(T)(reg)`, so the declaration has to change.

What is controlled evidence and what is one function:

The match and the scores above are one function.
