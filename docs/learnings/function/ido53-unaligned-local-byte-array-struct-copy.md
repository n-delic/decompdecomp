---
title: IDO 5.3 unaligned local byte-array struct copy (swl/swr vs sw)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

### What the function looked like and the exact compiler and flags

- Function: `func_8030A850` (renamed `sumMaskedBits` on match) in `aero-fighters-assaul` (N64, 55 instructions, leaf).
- Exact compiler and flags: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (saved per-function profile; 90 other functions in this project use it). The function's default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Behaviour: copies 6 bytes `{ 0x01, 0x02, 0x04, 0x08, 0x10, 0x20 }` from `D_8032AAFC` into a stack local at `0x20($sp)` using `lwl`/`lwr` + `swl`/`swr` for the first 4 bytes and `lbu`/`sb` for bytes 4–5, then runs a 4x-unrolled byte-sum loop over `0..arg0` accumulating `arg1 & sp20[i]` and returning `sum & 0xFF`.

### Source change and measured results

Measured with `fast_judge.py` and confirmed via MCP `suggest` (app judge):

1. **Saved best** (`s32 func_8030A850(s32 arg0, u8 arg1, s32 arg2)`, `Blk sp20; sp20 = *(Blk *)D_8032AAFC;`):
   - `ido-7.1 -O2` (own profile): **695**
   - `ido-7.1-ncc -O2`: **405**
   - `ido-5.3 -O2`: **600**
2. **Fix signature to `u8 func_8030A850(u8 arg0, u8 arg1)`** (matches callers; drops bogus `arg2` and `arg0 & 0xFF` mask):
   - `ido-7.1-ncc -O2`: 405 -> **285** (still 37 register diffs + 1 missing `move $a1, $t7`)
   - `ido-5.3 -O2`: 600 -> **300** (every single instruction and register matched except `sw $at, ($t8)` vs `swl $at, ($t8); swr $at, 3($t8)`)
3. **Rewrite local struct copy to `u8` array + indirect struct cast**:
   - `Blk sp20; sp20 = *(Blk *)D_8032AAFC; ... sp20.b[i]` -> `u8 sp20[6]; *(Blk *)sp20 = *(Blk *)D_8032AAFC; ... sp20[i]` (also verified with `u8 sp20[sizeof(Blk)];`):
   - `ido-5.3 -O2`: 300 -> **0 (byte-identical)**

Why (hypothesis, not confirmed in compiler source): under `ido-5.3 -O2`, a direct local `Blk sp20;` variable is 4-byte aligned on the stack, so IDO emits an aligned `sw $at, ($t8)` for `sp20 = *(Blk *)src`. Writing the local as a `u8` array and copying through `*(Blk *)sp20 = *(Blk *)src` prevents the direct-struct alignment assumption and emits `swl $at, ($t8); swr $at, 3($t8)`.

### Failed experiments

- Local array initializer `u8 sp20[6] = { 1, 2, 4, 8, 0x10, 0x20 };` under `ido-5.3 -O2`: **1200** (emits aligned `lw`/`sw` + `lhu`/`sh` and generates a different `.rodata` symbol layout).
- `-g3` on `ido-5.3 -O2` (**665**), `ido-7.1-ncc -O2` (**875**), `ido-7.1 -O3` (**1130**), and `-mips1` on `ido-5.3 -O2` (**720**): all worse.

### Reusable repair

- Added JSON rule `rules/unaligned_local_struct_copy.json` in `RetroReversing/decomp-repair` PR #3890 (gated on `swl` + `swr`, rewrites `Blk sp20; ... sp20 = *(Blk *)src; ... sp20.b[` -> `u8 sp20[sizeof(Blk)]; ... *(Blk *)sp20 = *(Blk *)src; ... sp20[`). Verified its generated child scores **300 -> 0** on `sumMaskedBits`.

### Scope of evidence

One N64 function (`sumMaskedBits`, 55 instructions, `ido-5.3 -O2`); the alignment explanation is a hypothesis based on observed `sw` vs `swl`/`swr` codegen.
