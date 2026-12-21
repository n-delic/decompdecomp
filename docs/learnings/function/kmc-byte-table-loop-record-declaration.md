---
title: a byte table stepped by a record stride is a declared record array, never a cast at the use (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 32-instruction N64 function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project default) that calls one
function for each 0x30-byte record of a table, passing the record's first byte and a float parameter, with the count a
halfword global read as `(s16)`. The target keeps the counter in `$s0` (zeroed before the guard), a byte offset in
`$s1`, and reads each byte as `lui $a0,%hi(T); addu $a0,$a0,$s1; lbu $a0,%lo(T)($a0)`; the count is reloaded with
`lhu; sll; sra` every iteration.

The source change, and the measured result before and after (scores, the judge used):

The saved best (20, register rows only: counter and offset in each other's saved registers) was m2c's guarded do-while
with a separate byte offset (`off += 24; off += 24;` from a search) and a `volatile u64 scratch;` frame pad. Exact (app
judge, 0):

```c
extern volatile u16 N;
typedef struct { u8 b; u8 pad[0x2F]; } Rec;
extern Rec T[];
for (i = 0; i < (s16) N; i++) {
    f(T[i].b, x);
}
```

`extern u8 T[][0x30];` with `T[i][0]` is exact too. No frame pad is needed: the `for` form gives the 0x30 frame by itself.
The `volatile` on the count is what keeps `lhu; sll; sra` (plain `u16` folds to `lh`, 920).

Library chain: m2c's form 237 -> `counter_companion` (`T[(i * 0x30)]`) 512 -> declaration retyped `u8 T[][0x30]`,
`T[i][0]` 257 -> `implied_loop_guard` 0. The retype is the step the library lacks (repair request 1797895724-7669,
the byte sibling of 1797879537-78ab); `prove_chain --families all` stalls at 20 from the saved best, its plain form and
m2c's form.

Failed experiments that would otherwise be repeated:

With the table declared `u8 T[]`, every spelling at the use stays at 465 in the final `for` loop:
`((u8 (*)[0x30]) T)[i][0]`, `(*(u8 (*)[][0x30]) T)[i][0]`, the same with `&T`, `((Rec *) T)[i].b`, `((u8 *) T)[i *
0x30]`, `T[i * 0x30]`, `*(T + i * 0x30)`. All of them make the table address a loop-invariant pointer (`lui; addiu
%lo` hoisted, `lbu 0($s1)`), not a symbol plus the offset folded into the load. The record declaration with m2c's
guarded do-while is 58 (counter zeroed after the guard) to 255 (the `<< 0x10` guard): the loop form matters too.

What is controlled evidence and what is one function:

One function, every score from the app's judge (`fast_judge` and the confirming `compile_and_diff`). That a cast at the
use never gives the `%lo(sym)(reg)` load while a declared array of records does is controlled within it (eight
spellings, one declaration change). Related: docs/learnings/finding/byte-address-sums-as-arrays.md.
