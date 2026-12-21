---
title: IDO -O2 thread loop matched via predecessor context after preferring read-bearing narrow signedness
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 70-instruction N64 scheduler thread loop (`func_8022CA30` at `0x8022CA30`, `16 mod 32`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): an infinite `while (1)` calling `osRecvMesg` and dispatching a 4-case `switch` plus `default: debugPrintf(...)`. Every instruction in the saved best (score 400) already matched except 4 missing `nop`s before the dead epilogue (`lw $ra; lw $s0..$s6; jr $ra; addiu $sp, 0x40` at `0x8022CB20`, 0 mod 32). Six contiguous matched predecessors (`func_8022C620`..`func_8022CA28`) reach the 32-byte-aligned start `0x8022C620`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, confirmed by `setup.py try`).
- `predecessor_units.unit` with the 6 contiguous matched predecessors in front of the saved best: 400 -> 100 (1 missing `nop`, 4 bytes short).
- Root cause: `func_8022C620` declared `extern s8 gRspTaskStateChar;` and only wrote to it (`= 0x61`), while `func_8022C6A4` and `func_8022C7C8` declared `extern u8 gRspTaskStateChar;` and read it (`!= 0x67`, `!= 0`). `predecessor_units.unit` picked the first scalar declaration (`s8`) and inserted `((u8) gRspTaskStateChar)` in `func_8022C6A4`, causing IDO to emit `lb` + extra instruction (+4 bytes, `func_8022C6A4` score 0 -> 160), which shifted `func_8022CA30` from `16 mod 32` to `20 mod 32` and dropped one epilogue alignment `nop`.
- Declaring `extern u8 gRspTaskStateChar;` (the read-bearing narrow type) without the cast: `func_8022C6A4` 160 -> 0 and `func_8022CA30` 100 -> 0 (byte-identical, all 7 functions verified exact by `predecessor_context.verified`).

Library and app changes this produced:

`src/decompnet/app/predecessor_units.py`: when reconciling same-width narrow integer `extern` declarations (`s8`/`u8`, `s16`/`u16`) across predecessor files, prefer a declaration from a file that reads the symbol over one that only writes it (`sb`/`sh` is identical for signed and unsigned, whereas a signed/unsigned read cast changes `lbu`/`lhu` into `lb`/`lh` + mask).

What is controlled evidence and what is one function:

The `s8` vs `u8` read-cast expansion (+4 bytes in `func_8022C6A4`, shifting `func_8022CA30`'s dead epilogue by 4 bytes) is measured on the exact 7-function unit. The fix is general for any IDO predecessor unit where an earlier write-only predecessor inferred the opposite signedness of a narrow global read by a later predecessor.
