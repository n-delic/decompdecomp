---
title: KMC -O2 reads a byte with lbu and two shifts, and a flag word twice, only when the memory is volatile
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction N64 analog-stick scaler, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. A loop over four pads tests a
`u16` flag word twice (`& 0x20`, then `& 0x10`) and, for each axis, calls a matched clamp helper with two stick bytes
converted to signed (`(s8) X[i]`, `(s8) Y[i] * 0.95f`). The target reloads the flag word after the first test's
branch (`lhu $v0, 0x0($s1); andi $v0, $v0, 0x20; beql $v0, $zero, L; addiu $s0, $s0, 2; lhu $v0, 0x0($s1)`) and reads
each byte with `lbu` and sign-extends it by hand (`lbu $a0, %lo(X)($a0)` ... `sll $a0, $a0, 24` ... `sra $a0, $a0,
24` in the `jal`'s delay slot). The saved best (m2c's draft, `extern char X[];` and `*(u16 *)p` casts) scored 2955
with one `lb` per byte and one `lhu` shared by both tests.

The source change, and the measured result before and after (scores, the judge used):

Both reads are of volatile memory (pad state the controller interrupt writes). The app's judge-worker
(`fast_judge.py`), confirmed by `compile_and_diff`:
- the byte arrays declared `extern volatile char X[];`: 2955 -> 405 alone;
- the two flag reads written `*(volatile u16 *)p`: 2955 -> 2550 alone;
- both: 0 (matched).
combine folds a byte load into the sign extension that follows it (`(sign_extend:SI (mem:QI))`, one `lb`) for every
plain spelling, but it never merges a volatile memory reference, so the QImode load stays a zero-extending `lbu` and
the extension stays two shifts. cse likewise shares a plain read across the first test's branch; a volatile read is
emitted at each use. decomp-repair #4366's rules `byte_extern_sign_extend_volatile` (declarations: `lbu %lo(G)` later
`sll` 24 in the target) and `reread_cast_pair_volatile` (two reads through one integer cast, the target's load /
`andi` / branch / slot / same load) each reproduce their step from the saved best, in either order.

Failed experiments that would otherwise be repeated:

With the flag reads volatile and plain byte arrays, these all compiled to `lb` (2550 each): `u8` arrays with `(s8)`
casts, `(s8)(s32) X[i]`, `(s8)(u16) X[i]`, `((s32)(X[i] << 24)) >> 24`, `*(s8 *)&X[i]`, and an `s8` local assigned in
the argument. The clamp helper's matched prototype `f32 (s32, f32, f32)` is right as m2c's `(s8, f32, f32)` was: the
sign extension is the caller's conversion either way. The library (0.6.1141, all 670 rules and every module) offered
no child that moved the saved best or either intermediate.

What is controlled evidence and what is one function:

One function. The combine and cse behaviour on volatile memory is GCC's documented rule (`volatile_refs_p`,
`MEM_VOLATILE_P` stop both), not measured separately here.
