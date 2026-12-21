---
title: IDO 5.3 -O2 multi-site by-value struct call staging and $at copy loop
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

### What the function looked like and the exact compiler and flags

A 75-instruction N64 matrix-draw wrapper (`drawRotatedViewMatrix`, formerly `func_8022149C` in `aero-fighters-assaul`) whose target frame is `0x108` bytes with `$ra` at `0x44($sp)` and three 64-byte stack matrices at `0x48($sp)`, `0x88($sp)`, and `0xC8($sp)`, plus two 12-byte unrolled struct-copy loops (`$t6/$t8/$t9` and `$t0/$t2/$t3` using `$at` as the load/store temporary) copying `0xC8($sp)` to `0x00($sp)..0x3C($sp)` before loading `$a0..$a3` from `0x00($sp)..0x0C($sp)` and calling two callees (`submitDrawItem`, `pushMatrixDrawCmd`).

The function's initial profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. Its exact profile is `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

### The source change, and the measured result before and after

The saved best (score `579` under `ido-7.1 -O2`) declared a fourth 64-byte local `Blk64 sp;` and wrote:

```c
sp = spC8;
calleeA(sp.w[0], sp.w[1], sp.w[2], sp.w[3]);
reset(&spC8);
sp = spC8;
calleeB(sp.w[0], sp.w[1], sp.w[2], sp.w[3]);
```

This added `0x10` bytes to the stack frame (`0x118` vs `0x108`) because IDO reserved a separate outgoing-argument area below `sp`.

1. **Pass the 64-byte struct by value at both call sites** (removing the `Blk64 sp;` staging local and both `sp = spC8;` copies, declaring `void calleeA(Blk64);` and `void calleeB(Blk64);`, and hoisting `typedef struct { s32 w[16]; } Blk64;` above both prototypes):
   - Under `ido-7.1 -O2`: **579 -> 120** (exact frame `0x108`, exact `$ra` at `0x44($sp)`, 24 register-only rows in the two struct-copy loops where IDO 7.1 allocates `$t8/$t7` / `$t3/$t2` instead of `$at`).
2. **Switch the function's compiler profile to `ido-5.3 -O2`** (same flags; verified via `compiler_experiments` trial `338336b308fd884c14f3` and applied via `suggest`):
   - Under `ido-5.3 -O2`: **120 -> 0** (byte-identical).

### Failed experiments and permuter gap

- Earlier sessions permuted the four `Blk64` declaration orders and tried `u8[0x40]` arrays and `stack_padding`/`stack_object_size` (all stayed at `579`), because the `0x00($sp)..0x3F($sp)` block is the MIPS O32 outgoing-argument area for a 64-byte by-value struct parameter, not a local variable.
- `decomp-repair`'s existing `byval_struct_call_arg` family (`staged_struct_copy_variants`) only removed the staging local and assignment when `assigns.len() == 1` (a single call site). On a staging local reused across two call sites, it emitted two single-site children that each kept `Blk64 sp;` and both `sp = spC8;` copies, worsening the score and blocking the search.

### Scope of evidence

- Single-function verified match (`579 -> 120 -> 0`) in `aero-fighters-assaul` via the app's exact judge (`compile_and_diff`, `compiler_experiments`, `suggest`).
- The `$at` vs `$t8/$t7` struct-copy-loop register difference between IDO 5.3 `-O2` and IDO 7.1 `-O2` is directly observed on identical C under the same flags.
