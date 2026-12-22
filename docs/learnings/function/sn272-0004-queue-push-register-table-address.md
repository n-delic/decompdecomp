---
title: A table address built in a register (la; sll; addu; sw 0) in a KMC game is SN GCC 2.7.2 build 0004 at -G8 -mips2, with the index shifted
kind: function
compiler: SN GCC 2.7.2 build 0004 (sn-n64-272-0004) -G8 -mips2 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 23-instruction N64 message-queue push in a game whose project profile is KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`:
if `((head + 1) & 0xF) != tail`, store the argument into a global `s32` table at the `volatile u16` head and step the
head. The target builds the table's address in a register and adds the scaled index:
`lui $v1, %hi(T); addiu $v1, $v1, %lo(T); sll $v0, $v0, 2; addu $v0, $v0, $v1; sw $a0, 0($v0)`.
KMC GCC 2.7.2 folds the symbol into the store (`lui $at; addu $at, $at, $v0; sw $a0, %lo(T)($at)`, the assembler's
`sw $a0, T($v0)` macro) for every spelling tried. The match is a per-function profile `sn-n64-272-0004 -G8 -mips2 -O2`
(a `compiler_experiments` trial, applied with `suggest`) and:

```c
extern s32 T[];
extern volatile u16 head;
extern u16 tail;

void push(s32 arg0) {
    if (((head + 1) & 0xF) != tail) {
        *(s32 *)((head << 2) + (s8 *)T) = arg0;
        head = (head + 1) & 0xF;
    }
}
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, the same worker the app uses), scoring version 2:

| source | KMC -G0 -mips3 -O2 | SN 0004 -G8 -mips2 -O2 |
|---|---|---|
| m2c draft: `extern M2C_UNK T; __base_T = T; *(s32 *)((head * 4) + (s8 *)__base_T) = arg0;`, `u16` return | 200 | 200 |
| `extern s32 T[];` (the draft loaded T's value: `lw`) | 320 | 35 (register rows only) |
| base copy inlined, `* 4` kept | 320 | 35 |
| `<< 2`, base copy kept | - | 35 |
| both | 320 | **0** |

The 35 is seven register rows: the index in `$v1` and the address in `$v0` where the target has them the other way
round. `(head << 2)` gives the target's assignment where `head * 4` does not; both orders of the sum's operands
(`(s8 *)T + head * 4`) score 35. The return type (`void` vs m2c's `u16`) changes nothing.
decomp-repair rule `m2c_base_array_shift_index` (#4117) writes both steps from the draft as one child; the profile probe
that has to come with it is on the repair list (a KMC target with this `la`/`addu` shape).

Failed experiments that would otherwise be repeated:

- KMC GCC 2.7.2, every spelling: plain subscript `T[head]`, `*(T + head)`, `s32 *p = T; p[head]` (all 1080: the
  head's second load is scheduled above the store; hypothesis, not checked in the source: an array element and a scalar
  global don't alias in 2.7.2's `MEM_IN_STRUCT_P` test), `&T[head]` into a local, byte sums through `(s8 *)`, `(u8 *)`, `(u32)`, base locals typed
  `s32 *` or `s8 *` (320; nine of them compiled to identical code). cse/combine always fold the symbol into the address.
- SN 0004 at `-G0 -mips2` or `-G0 -mips3`: 350 for the byte sum (35 at `-G8`). SN 0001: 320 at every `-G`. SN 0006:
  160 (`-G8 -mips2`) to 920 (`-G0`).
- SN 0004 with a plain subscript: 815-830.

What is controlled evidence and what is one function:

One function. Its matched neighbours (its callers and the functions beside it) are KMC and tiny; they compile the same
under both. A 96%-alike unmatched function (a sound-command push, best 205 under KMC) has the same `la`/`addu` store and
is the obvious next test of the profile.
