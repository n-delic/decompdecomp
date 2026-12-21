---
title: IDO pointer-walk array copy to struct assignment and IDO 5.3 block-copy $at signal
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

### What the function looked like and the exact compiler and flags

`func_8029997C` in `aero-fighters-assaul` (N64, 176 instructions), originally configured as `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 512) copied 9 words from `D_80324474` into a local stack array `s32 sp74[9]` using an explicit 3-word-per-iteration pointer-walk loop (`src = D_80324474; dst = sp74; do { dst[0] = src[0]; dst[1] = src[1]; dst[2] = src[2]; src += 3; dst += 3; } while (src != D_80324474 + 9);`).
Its frame was `0xa0` instead of the target's `0x98`, with an extra instruction in the copy loop and different temporary registers.
In the target assembly, the copy loop uses `$t9` (src), `$t8` (dst), `$t1` (end = `$t9 + 0x24`), and `$at` as the single temporary for all three `lw`/`sw` pairs (`0($t9)` / `-0xc($t8)`, `-8($t9)` / `-8($t8)`, `-4($t9)` / `-4($t8)`).

### The source change, and the measured result before and after

1. Replaced `s32 sp74[9];` and the manual `src`/`dst` pointer-walk copy loop with a single-member struct `typedef struct { s32 vals[9]; } Copy9;`, assigned `sp74 = *(Copy9 *)D_80324474;`, removed `src`/`dst`, and updated `sp74[...]` reads to `sp74.vals[...]`:
   - Keeping `Copy9 sp74;` after `s32 var_s4;`: **512 → 72** under `ido-7.1` (`fast_judge.py`; frame fixed `0xa0 → 0x98`, `sp74` at `0x70` instead of `0x74`).
   - Hoisting `Copy9 sp74;` first among locals (IDO lays out locals top-down from frame top): **72 → 70** under `ido-7.1` (`fast_judge.py` and app `compile_and_diff`; every instruction and stack offset matched, leaving only 14 register diffs: `$at` vs `$t0/$t1` in the copy loop and the resulting `$t2..$t4` vs `$t3..$t5` shift).
2. Tested `ido-5.3` on that exact revision via `compiler_experiments` and applied via `suggest`:
   - **70 → 0 (byte-identical)** under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.
   - Under `ido-5.3`, IDO's built-in block-copy loop uses `$at` as the word-copy temp; under `ido-7.1`, the same struct copy uses `$t1`/`$t0`.

Automated in `decomp-repair` as the Rust-only family `pointer_walk_array_struct_copy`.

### Failed experiments that would otherwise be repeated

- Writing a local array initializer `f32 sp74[3][3] = { { 1200.0f, 300.0f, 680.0f }, ... };` inside a block after the four `spawnVehiclePart` calls scored **72** under `ido-7.1` (same `$t1`/`$t0` copy loop, plus `sp74` shifted to `0x6c` below the outer locals and rodata size mismatch).
- Changing the element type from `s32` to `f32` (`Copy9f`) gave identical code (**72** under `ido-7.1`).
- Earlier agents' attempts with indexed `for` copy loops (1087–2028) and `f32 fv = 90.0f` locals (518, frame `0xa8`) were worse because IDO already CSEs `90.0f` into `$f20` and only a struct assignment triggers IDO's 3-word block-copy loop.

### What is controlled evidence and what is one function

- Controlled on `func_8029997C` with the exact judge (`fast_judge.py` and app `compile_and_diff` / `compiler_experiments`): `512 → 72` (struct copy) `→ 70` (hoist struct decl first) `→ 0` (`ido-5.3`).
- The `$at` vs `$t0/$t1` block-copy register difference is a general `ido-5.3` vs `ido-7.1` compiler fingerprint for 3-word-per-iteration struct copies (one-function observation here; compiler source is unavailable for IDO).
