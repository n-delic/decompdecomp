---
title: "IDO 5.3 u8-indexed circular doubly-linked record loops"
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

# IDO 5.3 `u8`-indexed circular doubly-linked record loops (`func_80302C60`)

## Function & Result

- **Project:** `aero-fighters-assaul` (N64), `func_80302C60` (58 instructions)
- **Before:** score `400` under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (m2c draft with `s32` `(v + 1) & 0xFF` counters, `((v * 9) << 2)` factored stride, and raw `M2C_FIELD` offsets)
- **After:**
  - Typed `u8` `for` loops over embedded 64-element `0x24`-byte record array: score `190` under `ido-7.1 -O2`
  - Same source under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: score `0` (byte-identical, applied via `compiler_experiments` trial + `suggest`)

## Symptom & Diagnosis

1. **Two `multu` instructions per iteration (`multu $v1, $a2` and `multu $v0, $a1`, both `0x24`):**
   - In the target, loops 1 and 2 initialize a circular doubly-linked list over 64 records of size `0x24` starting at `arg0 + 0x2024`:
     - `arg0->nodes[i].prev = &arg0->nodes[i - 1]` (`i = 1..63`, plus `nodes[0].prev = &nodes[63]`)
     - `arg0->nodes[i].next = &arg0->nodes[i + 1]` (`i = 0..62`, plus `nodes[63].next = &nodes[0]`)
   - Because `i` is `u8`, `(i - 1)` and `(i + 1)` promote to `s32` while `nodes[i]` indexes by `u8`, causing IDO `-O2` to emit two separate `multu`s by `0x24` instead of strength-reducing a single pointer.
   - m2c decompiled the `u8` loop counter as paired `s32` variables with `(v + 1) & 0xFF` and `((var_v0 * 9) << 2)`, leaving an extra `sll $a2, $a2, 2` and wrong constant `9` instead of `0x24`.

2. **Remaining `ido-7.1` vs `ido-5.3` signature (`190 -> 0`):**
   - Under `ido-7.1 -O2`, the clean `u8` `for`-loop source compiled identically in structure (190) except for `u8` loop increment register allocation:
     - Loops 1 & 2: target (`ido-5.3`) writes `andi $v1, $v0, 0xff; slti $at, $v1, N; move $v0, $v1`, whereas `ido-7.1` writes `andi $v0, $v0, 0xff; slti $at, $v0, N; move $v1, $v0`.
     - Loop 3: target (`ido-5.3`) writes `andi $t0, $v0, 0xff; slti $at, $t0, 0x40; move $v0, $t0`, whereas `ido-7.1` writes `andi $v0, $v0, 0xff; slti $at, $v0, 0x40` with no `move` (57 insns vs 58).
   - Spelling variants (`++i`, `do { ... } while (++i < N)`, `i <= N - 1`) compiled to identical instructions under `ido-7.1`, confirming a compiler-version difference (`ido-5.3` vs `ido-7.1`).

## Automation

- Added Rust-only `decomp-repair` family `ido_u8_strided_record_loops` (`RetroReversing/decomp-repair#3763`), which recovers the embedded record array and `u8` `for` loops directly from m2c's masked `s32` strided `M2C_FIELD` loops (`400 -> 190` under `ido-7.1`, `400 -> 0` under `ido-5.3`).
