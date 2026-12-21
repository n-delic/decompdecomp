---
title: IDO by-value 8-byte-aligned struct argument O32 padding (Mtx/Blob)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

### What the function looked like

`aero-fighters-assaul` `func_80222D4C` (54 instructions, N64, originally profiled under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` at saved best 395, and 350 under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`).

The function takes a 64-byte `Mtx` by value, increments `gDrawSlotIndex`, checks capacity with `uvSysPropsCheckCapacity(gDrawSlotIndex, sDlNdbmtxsStr2, gDlQueryValues + 2)`, and passes the 64-byte struct by value as the second argument to `func_80228EB0(dst, b)`.

In the target assembly, `$a0` receives `dst`, `$a1` is untouched, and the 64-byte struct copy loop writes to `0x8($sp)..0x47($sp)` before loading `$a2 = 0x8($sp)` and `$a3 = 0xC($sp)` for `jal func_80228EB0`. Four earlier sessions misread the untouched `$a1` as reusing `sDlNdbmtxsStr2` across the first call and kept a 4-byte-aligned `typedef struct { s32 w[16]; } Blob;` with a spurious second argument `func_80228EB0(dst, sDlNdbmtxsStr2, b)`.

### Source change and measured result

Two changes together:
1. Promote `typedef struct { s32 w[16]; } Blob;` to an 8-byte-aligned union `typedef union { s64 align; s32 w[16]; } Blob;`.
2. Drop the spurious second argument (`sDlNdbmtxsStr2`) so the call is `func_80228EB0(gDrawSlotBuffers[gActiveBufferIdx] + (gDrawSlotIndex << 6), b);`.

Under MIPS O32 ABI, an 8-byte-aligned aggregate at argument index 1 (after a 4-byte pointer in `$a0`) automatically skips `$a1` (`0x4($sp)`) for alignment padding and begins at `0x8($sp)` (`$a2`, `$a3`, ...).

Measured with `fast_judge.py` and confirmed via MCP `suggest`:
- `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: **395 -> 50** (only the struct-copy loop's `$t6/$t7/$t9` vs `$at` temporaries remained).
- `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **350 -> 0** (byte-identical; `ido-5.3` emits `$at` temporaries in the struct-copy loop).

Implemented as Rust-only `decomp-repair` family `byval_struct_align8_arg` (`RetroReversing/decomp-repair#3756`).

### Failed experiments that would otherwise be repeated

- Trying to make IDO CSE `sDlNdbmtxsStr2` into `$a1` across `uvSysPropsCheckCapacity` via a local `char *s`, moving the call into an `else` branch, or reordering before `gDrawSlotIndex += 1`: all stayed at 395 (`ido-7.1`) / 350 (`ido-5.3`) because `$a1` is O32 alignment padding, not a live argument.
- Dropping the dummy argument without 8-byte alignment shifts the struct to `0x4($sp)` (`$a1..`), and adding 8-byte alignment without dropping the dummy argument keeps the spurious `lui/addiu $a1`. Both edits must be applied together.

### Controlled evidence vs. one function

- Controlled: `decomprepair run byval_struct_align8_arg` on the saved best reproduces the exact `395 -> 50` (`ido-7.1`) and `350 -> 0` (`ido-5.3`) transition in one child.
- One function: verified on `aero-fighters-assaul` `func_80222D4C`; the O32 8-byte aggregate alignment rule applies generally to MIPS N64 `Mtx`/8-byte-aligned by-value structs.
