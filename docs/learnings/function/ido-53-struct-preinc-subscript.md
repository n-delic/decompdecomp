---
title: IDO 5.3 struct preincrement array subscript scheduling
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

## Function and compiler
- `aero-fighters-assaul` `func_8030F364` (52 instructions), saved best score 290 under `ido-7.1` and 60 under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (same compiler profile as sibling `func_8030DC9C` and 119 other matched functions in the project).
- Under `ido-5.3`, the saved C differed by a single reordered instruction: the target emits `sll $t0, $t9, 1; addu $t1, $a0, $t0; sh $t9, 0x1c4a($a0); lh $t2, 0x1c34($t1)` whereas the candidate emitted `sh $t9, 0x1c4a($a0)` before `addu $t1, $a0, $t0`.

## Source change and measured result
Before (`best.c`, score 290 under `ido-7.1`, score 60 under `ido-5.3`):
```c
temp_v0 = M2C_FIELD(arg0, s16 *, 0x1C4A) + 1;
M2C_FIELD(arg0, s16 *, 0x1C4A) = temp_v0;
if (arg1 != M2C_FIELD((arg0 + (temp_v0 * 2)), s16 *, 0x1C34)) {
```

After (score **0**, byte-identical, verified via `fast_judge.py` and `suggest` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`):
```c
typedef struct {
    u8 _pad0[0x1C34];
    s16 arr[11];
    s16 idx;
} __repair_idx_arr_0;
...
if (arg1 != ((__repair_idx_arr_0 *)arg0)->arr[++((__repair_idx_arr_0 *)arg0)->idx]) {
```

Automated as Rust-only `decomp-repair` family `struct_preinc_subscript` (`RetroReversing/decomp-repair#3652`), which produces a single child from `best.c` that scores 0 under `ido-5.3`.

## Failed experiments
All measured under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` with `fast_judge.py`:
- `M2C_FIELD(arg0, s16 *, (temp_v0 * 2) + 0x1C34)` (parentheses matching `func_8030DC9C`): 60 (same `sh`/`addu` reorder).
- Separate store on a typed struct (`temp_v0 = arg0->idx + 1; arg0->idx = temp_v0; if (arg1 != arg0->arr[temp_v0])`): 60.
- `arg0->idx++; if (arg1 != arg0->arr[arg0->idx])`: 1020.
- Raw `M2C_FIELD` preincrement without a struct (`if (arg1 != M2C_FIELD(arg0, s16 *, (++M2C_FIELD(arg0, s16 *, 0x1C4A) * 2) + 0x1C34))`): 1160.
- `((s16 *)(arg0 + 0x1C34))[++M2C_FIELD(arg0, s16 *, 0x1C4A)]`: 1020.

## Scope of evidence
- One-function observation on IDO 5.3 (IDO's source is not public, so the scheduling mechanism is a hypothesis inferred from the emitted assembly).
