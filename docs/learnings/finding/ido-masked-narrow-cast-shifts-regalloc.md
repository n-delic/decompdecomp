---
title: IDO redundant narrow cast before bitmask shifts temporary register allocation
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_80222B90` (75 instructions, straight-line display-list viewport + scissor builder followed by four `s16` global stores).
- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 70, 14 register-only diffs) had a redundant `(unsigned short)` cast inside the second `gRawWords` `w1` operand:
  `((((unsigned short) ((s32) (((f32) (p->field_A)) * 4.0f))) & 0xFFF) << 0xC)`
  followed by a `do { u8 *temp_a1_2; temp = p->field_8; gDrawRectLeft = temp; } while (0);` wrapper.

The source change, and the measured result before and after (scores, the judge used):

- Step 1: Drop the redundant `(unsigned short)` cast before `& 0xFFF` (`((unsigned short) ((s32) ...)) & 0xFFF` -> `((s32) ...) & 0xFFF`).
  - Measured with `fast_judge.py`: **70 -> 40** (all 6 register diffs in the second `gRawWords` expression disappeared; only the four trailing `lh`/`sh` pairs remained shifted by one register).
  - Automated in Rust-only `decomp-repair` family `masked_narrow_cast_drop` (RetroReversing/decomp-repair#3337).
- Step 2: Strip the `do { u8 *temp_a1_2; temp = p->field_8; gDrawRectLeft = temp; } while (0);` wrapper back to `gDrawRectLeft = p->field_8;`.
  - Measured with `fast_judge.py` and verified byte-identical via `compile_and_diff`: **40 -> 0** (rev `03723770ffc08ed52e6a`).
- Hypothesis (unconfirmed in IDO source): even though `(unsigned short)` before `& 0xFFF` emits no extra mask instructions, the extra narrowing conversion node perturbs IDO's circular temporary register allocator for the remainder of the expression, while the `s16 temp` local claims `$v1` and shifts the trailing `lh`/`sh` sequence by one register.

Failed experiments that would otherwise be repeated:

- Stripping the `do { temp = ...; gDrawRectLeft = temp; } while (0);` wrapper alone (while keeping `(unsigned short)`): **70 -> 90** (regressed alone, which is why greedy search stayed trapped at 70).
- Replacing `u8 *temp_v0` + `gRawWords` with a typed `Win *w = &gGfxWindowTable[arg0]` pointer: **70 -> 265**.
- Swapping the OR operand order in `w1`: **70 -> 325**.

What is controlled evidence and what is one function:

- Controlled single-edit ablation on one function (`func_80222B90`) under exact IDO 7.1 judge (`fast_judge.py` and app `compile_and_diff`).
