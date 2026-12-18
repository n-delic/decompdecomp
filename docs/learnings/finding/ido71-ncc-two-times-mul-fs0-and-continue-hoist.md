---
title: IDO 7.1 NCC keeps 2.0f * x as mul.s (enabling $fs0 save and arg2 coloring) where cfe folds it to add.s
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

`func_8029F24C` in `aero-fighters-assaul` (N64, 81 instructions), built with
`ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (the project default is C
`ido-7.1` with the same flags).

In the target assembly, the function:
- saves `$fs0` (`sdc1 $fs0, 0x18($sp)`) with a `0x98` frame and moves `arg2` into `$fs0` (`mtc1 $a2, $fs0`) across `jal math_mtx4Identity`;
- stores unused `arg1` to its home slot (`sw $a1, 0x9C($sp)`);
- after consuming `arg2` in `add.s`, reloads `2.0f` into `$fs0` (`lui $at, 0x4000; mtc1 $at, $fs0`) and multiplies `mul.s $ft3, $fs0, $ft2` inside the loop.

The saved best under `ido-7.1` (score 320) had substituted `a2f` for `2.0f` and an unfaithful `(*(int *)&arg1)` extra call argument just to keep `$fs0` live. Every faithful source with `2.0f` under `ido-7.1` (C `cfe`) scored 1400–1949 because `cfe` strength-reduces `2.0f * x` to `x + x` (`add.s $f10, $f2, $f2`). Without the hoisted `2.0f` constant in `$fs0`, `uopt` no longer saves `$fs0`, shrinks the frame from `0x98` to `0x90`, and spills `arg2` to `0x98($sp)`.

The source change, and the measured result before and after (scores, the judge used):

All scores measured with the app's standalone judge (`fast_judge.py`) and confirmed with `suggest` (exact match recorded by the app):

1. Switch compiler from `ido-7.1` to `ido-7.1-ncc` on the clean faithful source (`2.0f * *(f32 *)(arg0 + 0x138C) * t * t`, 1-arg `math_mtx4Identity(sp58)`): **1949 -> 115**. `edgcpfe` emits `lui $at, 0x4000; mtc1 $at, $fs0; mul.s $f10, $f20, $f8`, saves `$fs0`, colors `arg2` into `$fs0`, restores the `0x98` frame, and emits `sw $a1, 0x9C($sp)`.
2. Write `pos->x = vel->x + pos->x` (addend order matching target `lwc1 0x1298` before `0x1310`): **115 -> 45** (only the 3 hoisted loop constants rotated: `$s5=0xA, $s4=1, $s3=0xC` vs target `$s5=1, $s4=0xC, $s3=0xA`).
3. Rewrite `do { if (*(s16 *)(p + 0x68) >= 0) { ... } i++; p += 0x1DC; } while (i != 10);` to `for (i = 0, p = arg0; i < 10; i++, p += 0x1DC) { if (*(s16 *)(p + 0x68) < 0) continue; ... }`: **45 -> 0** (byte-identical). With the inverted `continue` guard in a `for` loop, `uopt` assigns `$s5=1, $s4=0xC, $s3=0xA` and schedules `move $s1, $zero` before `move $s0, $s2`.

Diagnostic takeaway for future `ido-7.1` N64 C++ functions (e.g. look-alike `func_8028B070`): seeing `lui $at, 0x4000; mtc1 $at, $fs0; mul.s` (an un-folded `2.0f * x` multiply) together with an unused-parameter home-slot store `sw $a1, frame+4($sp)` is a strong indicator of `ido-7.1-ncc` rather than `ido-7.1`.

What is controlled evidence and what is one function:

The `ido-7.1` vs `ido-7.1-ncc` `2.0f * x` (`add.s` vs `lui/mtc1/mul.s`) difference is controlled (identical source, two drivers of one install: 1949 vs 115). The `for` + `continue` hoisted-constant register assignment is one function (`func_8029F24C`).
