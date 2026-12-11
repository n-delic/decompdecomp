---
title: Nested strided-record cursor and byte-stepped inner loop under IDO 7.1
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

72-instruction N64 text-row renderer (`func_8028EF24` in `aero-fighters-assaul`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 15) used m2c's raw byte-offset pointer walk (`var_s2 = arg0; ... var_s2 += 0x3A; var_s4 += 1; } while (var_s4 != 6);`),
a guarded byte-stepped inner loop (`if ((*(s16 *)((s8 *)var_s2 + 0x1D8)) >= 0) { var_s0 = 0; do { ... var_s0 += 2; } while (((*(s16 *)((s8 *)var_s2 + 0x1D8)) * 2) >= var_s0); }`),
an explicit row-stride shift expression `arg0 + (((var_s4 * 29) << 1)) + var_s0 + 0x1A8`,
and nested `do { } while (0)` fences (without the fences, `plain.c` scored 1554).
The remaining 3 register diffs were around the `var_s4 * 0x3A` address calculation:
target emitted `sll $t8, $t8, 1; addu $t9, $s3, $t8; addu $t0, $t9, $s0`, whereas the saved best emitted
`sll $t9, $t8, 1; addu $v0, $t9, $s3; addu $t0, $v0, $s0`.

The source change, and the measured result before and after (scores, the judge used):

Rewrote the raw byte-offset cursor and byte-stepped inner loop into a typed 58-byte (`0x3A`) row struct inside an outer object struct (`rows[6]` at offset `0x1A4`, with `s16 a_4[24]` at `+4`), replaced both `do`/`while` loops with natural `for (i = 0; i < 6; i++)` and `for (j = 0; j <= arg0->rows[i].f_34; j++)`, and stripped all `do { } while (0)` fences.
Measured with `fast_judge.py` and confirmed via `setup.py try` (`compile_and_diff`):
- Saved best (`best.c`): 15 -> 0 (byte-identical, zero scaffolding).
- Plain form (`plain.c`): 1554 -> 0 (byte-identical, zero scaffolding).
- Both K&R `s32` prototypes and typed `void` prototypes scored 0.

Automated as Rust-only `decomp-repair` family `nested_strided_record_for_loop` (`RetroReversing/decomp-repair#2945`), which reproduces 15 -> 0 from `best.c` and 1554 -> 0 from `plain.c` in one step.

Failed experiments that would otherwise be repeated:

- Replacing only `(((var_s4 * 29) << 1))` with `(var_s4 * 0x3A)` in `best.c` (keeping the raw pointer walk and fences): 15 -> 40 (`cand1`/`cand2`) or 15 -> 35 (`cand3`/`cand4`). Although `sll $t8, $t8, 1; addu $t9, $s3, $t8` matched target exactly, IDO still allocated `$v0` for `addu $v0, $t9, $s0`, shifting `$t0..$t3` down by one register.
- Changing callee prototypes from `s32` to `void` on the raw pointer walk (`cand7`): unchanged at 35.

What is controlled evidence and what is one function:

One function (`func_8028EF24`) under IDO 7.1 `-O2 -mips2`; the controlled comparison between `cand3`/`cand4` (35, raw byte-stepped loops with `* 0x3A` / `Stride3A` cast) and `cand5`/`cand6` (0, typed `rows[6]` struct + natural `for` loops) shows that the natural indexed `for` loops and typed struct array — not just the `* 0x3A` spelling or `void` prototypes — eliminate the extra `$v0` allocation and remove all `do { } while (0)` scaffolding.
