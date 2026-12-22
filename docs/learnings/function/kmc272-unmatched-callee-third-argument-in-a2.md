---
title: A narrowed product kept in $a2 and branched on is an unmatched callee's third argument (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 29-instruction N64 sound-command sender (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It builds a command word from
a flag, computes `s16 vol = arg1 * 0x8A`, and calls one of two unmatched callees: `stop(cmd)` when `vol == 0`, else
`send(cmd, arg0, ...)`. m2c declared both callees with two parameters. The target narrows the product with
`sll $v0, $v0, 17; sra $a2, $v0, 16` and branches on `$a2`; every spelling of the C branched on `$v0` (`bnez $v0`) with
the `sra` missing (one missing row, 105). The only use that keeps a narrowed value in `$a2` across the branch is a call
argument: `send`'s prologue copies `$a0`, `$a1` and `$a2` into saved registers, so it takes three.

The source change, and the measured result before and after (scores, the judge used):

`send(cmd, arg0, vol);` with its prototype widened to `(s32, s16, s16)`: 105 -> 0 (fast_judge, then the app's judge).
Dropping the stray second argument m2c gave `stop` (its prologue reads only `$a0`) changed nothing (105 alone) and is
not needed for the bytes.

Failed experiments that would otherwise be repeated:

Earlier attempts retyped `vol` (`s32`: 925) and the parameter (`s32 arg1`: 475). prove_chain with all families on the
pinned library found no child. The library's `missing_call_argument_local` has this exact child but declines it on the
target's listing: its register-setup scan treats every `s`-prefixed op as a store (so `sra $a2` is not a write) and resets
at each `jal` in text order (so the `$a2` written before the branch over `stop`'s call is lost for `send`); repair
request 1797899639-05b8. A third gap shows on the full listing: the prologue parks `arg0` with `addu $a3, $a0, $zero`
and reads it back as `sll $a1, $a3, 16` before `send`'s `jal`, so once the written registers are carried across the
branch, the scan's highest written register makes `send` a four-argument call and slot 3 has no local; a register
read into another argument register before the `jal` is a scratch, not an argument (repair request 1797900093-5c9f).

What is controlled evidence and what is one function:

Two functions: the twin with `* 0x2C` and `0x23B` matched with the same edit alone (105 -> 0, app's judge), adapted
from the first one's C; current decomp-repair main (0.6.1123, `propose --asm`) offered 44 children there, none better. Reading an unmatched callee's prologue for the argument
registers it saves is the general check: `signatures.py` reported nothing here because both callees are unmatched and
the header gave two parameters.
