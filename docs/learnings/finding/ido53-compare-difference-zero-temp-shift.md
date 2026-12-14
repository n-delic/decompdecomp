---
title: IDO 5.3 difference-zero guard shifts trailing temporary registers by one
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-14
family: compare_difference_zero
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_8022B460` (96 instructions, N64, Paradigm `uv` media-copy helper) built under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (switched from the project default `ido-7.1`, which elided the delay-slot `move $a0, $t2` of `beq $s0, $a3`).
- After matching the unaligned halfword crash store (`*(u16 *) 1 = 0;` emits `srl $at, $zero, 8; sb $at, 1($zero); sb $zero, 2($zero)`), local parameter copies (`dst = dst_in; src = src_in;`) for prologue `sw $ra` scheduling, and indexed RAM copy loop (`dst_in[i] = ((u8 *) src)[i]`) for the `-0x50` frame size, the only remaining diff was five temporary-register rows in the trailing byte-copy loop (`addiu $t3, $sp, 0x3c; addu $a0, $zero, $t3; lbu $t4, ($a0); sb $t4, -1($v1); lbu $t4, ($a0)` vs target `$t4` / `$t5`).

The source change, and the measured result before and after (scores, the judge used):

- Rewriting `if (len != (u32) a3)` to `if (len - a3 != 0)` (one line) dropped the isolated `fast_judge.py` score under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` from **25 to 0** (exact byte-for-byte match, confirmed via `compiler_experiments` + `suggest`, live score **105 -> 0**).
- Hypothesis (compiler source unavailable for IDO): both forms lower to the same `beq $s0, $a3` branch, but evaluating `len - a3` allocates an extra temporary slot (`$t3`) during expression lowering, shifting subsequent temporaries in the trailing loop from `$t3/$t4` to `$t4/$t5`.
- Automated in `RetroReversing/decomp-repair` as Rust-only family `compare_difference_zero` (PR #3352), verified with `decomprepair propose --only compare_difference_zero` + `fast_judge.py` (**25 -> 0**).

Failed experiments that would otherwise be repeated:

- Keeping `ido-7.1` always folded `and $t2, $a0, $at` into `$a0` and dropped `move $a0, $t2` (score 135 on the exact `ido-5.3` source).
- Changing `u8 buf[8]` to `char buf[8]`, `union { u32 w[2]; u8 b[8]; }`, `&buf[0]`/`&buf[4]`, `((u8 *)dst)[i]`, or `*(s16 *) 1 = 0` did not shift `$t3/$t4` to `$t4/$t5` (all remained at score 27/38).
- Declaring separate `u8 *d; u8 *s;` locals for the first loop grew the frame from `-0x50` to `-0x58` (score 2).

What is controlled evidence and what is one function:

- Single-function observation on `aero-fighters-assaul` `func_8022B460`; the isolated before/after diff (`if (len != (u32) a3)` -> `if (len - a3 != 0)`) is a single-line controlled A/B check (25 -> 0).
