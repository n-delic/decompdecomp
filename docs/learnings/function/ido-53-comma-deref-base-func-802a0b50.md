---
title: IDO 5.3 direct-pointer comma deref base and struct copy registers
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

`func_802A0B50` (110 instructions, N64 `aero-fighters-assaul`) was saved at score 110 under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (22 regalloc-only rows). After a `void` call (`func_8030888C`), the target loaded `lw $v0, 0x14($s0)` for a float store at `+0x7160`, copied a 28-byte struct (`D_80324820`) to `0x34($sp)` using `$at`/`$t3` off `$t1`, indexed a float out of `sp34`, and called `func_803036F8` with `lw $a0, 0x14($s0); addiu $a0, $a0, 0x6b8`.

The source change, and the measured result before and after (scores, the judge used):

1. Removed the `arg0_in` copy (`u8 *arg0 = arg0_in;`), ordered locals `f32 f; u8 *t; Blk sp34;` so `sp34` stayed at `0x34($sp)`, inlined `*(u8 **)(arg0 + 0x14) + 0x6B8` into the `func_803036F8` call, declared `extern Blk D_80324820; sp34 = D_80324820;`, and comma-wrapped the nested dereference store base: `*(f32 *)((0, *(u8 **)(arg0 + 0x14)) + 0x7160) = 9.0f;`. Under `ido-7.1`, `fast_judge.py` and `setup.py try` scored `110 -> 70` (leaving only the 14 register rows of the struct copy: target `$at`/`$t3` vs `ido-7.1` `$t3`/`$t2`).
2. Switching the per-function profile to `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` via `compiler_experiments` + `suggest` gave `70 -> 0` (byte-identical).
3. Controlled ablation under `ido-5.3` (`fast_judge.py`): removing `(0, ...)` from the same source raised the score `0 -> 120`; wrapping the store in `do { *(f32 *)((0, ...) + 0x7160) = 9.0f; } while (0);` scored `45`.

Failed experiments that would otherwise be repeated:

- Under `ido-7.1`, `sp34 = D_80324820;` uses `$t3`/`$t2` instead of `$at`/`$t3`; the `$at`/`$t3` struct-copy register pair is an `ido-5.3` signature.
- Earlier agents tried splitting the `+0x7160` store through `t = *(u8 **)(arg0 + 0x14)` (`140`, worse) or adding a new pointer local (grew frame `0x58 -> 0x60`).
- Existing `decomp-repair` family `ido_void_call_comma_deref_base` missed this shape because it required an explicit `(char *)`/`(s8 *)`/`(u8 *)` cast around the inner deref and omitted the plain `(0, ...)` variant when the preceding callee was already `void`. Extended in `RetroReversing/decomp-repair` PR #3357 (`120 -> 0` on the before-edit source).

What is controlled evidence and what is one function:

Controlled single-edit ablation on `func_802A0B50` under `ido-5.3`: plain store (`120`) vs `do { ... (0, ...) ... } while (0);` (`45`) vs plain `(0, ...)` (`0`). One-function observation for the `ido-5.3` `$at`/`$t3` struct-copy register pair (hypothesis, compiler source unavailable).
