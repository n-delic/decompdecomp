---
title: IDO 5.3 u8 for-loop delay slot and unsigned base-first addu order
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

Aero Fighters Assault `func_802A1B60` (80 instructions, part of a 10+ twin family of pool-allocator helpers) stalled at score 77 under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. The target assembly had:
- a `u8` loop counter whose back-edge emitted `addiu $s0, $s0, 1; andi $t0, $s0, 0xff; slt $at, $t0, $t1; bnez $at, loop; or $s0, $t0, $zero` (non-likely `bnez` with the copy in its delay slot, whereas `ido-7.1 -O2` emits `bnel` with `sll` in the delay slot for `for (i = 0; i < *arg1; i++)`),
- a 4-byte stack spill at `0x2C($sp)` (instead of `0x28($sp)` when `i` was declared `s32` to work around `ido-7.1`'s `bnel`),
- `lbu $a3, 0x4b($sp)` loading `arg2` into `$a3` ahead of a varargs call (`func_80231A24`),
- `addu $a1, $s1, $t0` (base pointer `$s1` first, scaled index `$t0` second) before `jal func_802A4CF0`.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` and confirmed via MCP `suggest` (exact match, score 0):
1. Switch per-function profile from `ido-7.1` to `ido-5.3` with the same flags (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) and write a plain `u8 i; for (i = 0; i < *arg1; i++)` loop with `s32 *arg0`: **77 -> 55** (fixes all loop instructions, `0x2C($sp)` stack offset, and loop register numbering; only 11 regalloc rows remain).
2. Restore the dropped 4th varargs argument `arg2` in `func_80231A24(D_803249B8, arg4, *arg1 + 1, arg2);`: **55 -> 5** (places `arg2` in `$a3`, fixing 10 of 11 regalloc rows).
3. Rewrite `sp2C = &arg0[i];` as `sp2C = (s32 *)((u32)arg0 + (u32)i * 4);` (`pointer_index_u32_base_first` in `decomp-repair`): **5 -> 0** (flips `addu $a1, $t0, $s1` to `addu $a1, $s1, $t0` without perturbing register allocation).

Failed experiments that would otherwise be repeated:

- Under `ido-7.1 -O2`, every `u8 i` loop spelling (`for`, `while`, `do-while`, `goto` with `++i`) emits `bnel $at, $zero` (score 470-3663); using `s32 i` + `v = (u8)i; i = v;` avoids `bnel` but allocates `andi` to `$v0` instead of `$t0` and shifts `sp2C` to `0x28($sp)` (score 77).
- Under `ido-5.3 -O2`, signed integer pointer arithmetic (`(s32 *)((s32)arg0 + i * 4)`, `(s32 *)(i * 4 + (s32)arg0)`, `(s32 *)((u8 *)arg0 + i * 4)`, as emitted by `pointer_index_int_form`) regresses 5 -> 791. Only casting both operands to `u32` with the base first (`(s32 *)((u32)arg0 + (u32)i * 4)`) scores 0.
- `arg0 + i`, `i + arg0`, and `&i[arg0]` all keep `addu $a1, $t0, $s1` (score 5).

What is controlled evidence and what is one function:

Single-function controlled progression on `func_802A1B60` (77 -> 55 -> 5 -> 0), directly applicable to its 100%-similar sibling cluster (`func_802A2880`, `func_802A29C0`, `func_802A2C30`, `func_802A2D70`, `func_802A2EB0`, `func_802A3120`, `func_802A3260`, `func_802A33A0`, `func_802A3870`, `func_802A39B0`). `pointer_index_u32_base_first` is verified in `decomp-repair` (`cargo test --release` + `decomprepair run` 5 -> 0).
