---
title: IDO 7.1 NCC emits small switch beq chains in source order with a trailing branch instead of sorting cases
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`func_802C3344` in `aero-fighters-assaul` (N64, 73 instructions), built with
`ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (the project default is C
`ido-7.1` with the same flags).

In the target assembly, the 3-case `switch` on `arg0->field_4` (arms laid out in source order `12, 10, 11`) dispatches
via a linear `beq` chain in **source order** followed by an unconditional branch to the join:
- `addiu $at, $zero, 0xc; move $a0, $s0; beq $v0, $at, .L_case12`
- `addiu $at, $zero, 0xa; beq $v0, $at, .L_case10; move $a0, $s0`
- `addiu $at, $zero, 0xb; beq $v0, $at, .L_case11; move $a0, $s0`
- `b .L_join; addiu $t6, $v1, -1`

Under `ido-7.1` (C `cfe`), the exact same 3-case `switch` sorts the comparisons in ascending order (`0xa, 0xb, 0xc`) and
inverts the last comparison into a `bnel` fallthrough into the first arm (`case 12`), scoring **830**. Earlier agents
added a dummy `case 13: break;` under `ido-7.1` to suppress the `bnel` and restore `move $a0, $s0` scheduling (reaching
**360**), which still emitted sorted `0xa, 0xb, 0xc` plus an extra `addiu $at, 0xd; beql` tail.

The source change, and the measured result before and after (scores, the judge used):

All scores measured with the app's standalone judge (`fast_judge.py`) on the identical 3-case `switch` source (no dummy
`case 13: break;`), and confirmed with `compiler_experiments` + `suggest` (exact match recorded by the app):

- `ido-7.1` (project default, same flags): **830** (sorted `0xa, 0xb, 0xc` + `bnel` fallthrough)
- `ido-5.3`, `ido-6.0`, `ido-5.2` (same flags): **830** (identical sorted `0xa, 0xb, 0xc` + `bnel`)
- `ido-7.1` with dummy `case 13: break;` (saved best): **360** (sorted `0xa, 0xb, 0xc` + extra `0xd` `beql`)
- `ido-7.1-ncc` (same flags, dummy `case 13: break;` removed): **0** (byte-identical)

Diagnostic takeaway for IDO-built N64 games: when a target's small `switch` emits a linear `beq` chain in non-sorted
source order (e.g. `12, 10, 11`) with a trailing unconditional `b` rather than ascending comparisons and a `bnel`
fallthrough, probe `ido-7.1-ncc` (`edgcpfe`) before adding dummy switch cases or rewriting to `if`/`else`.

What is controlled evidence and what is one function:

The `ido-7.1-ncc` vs `ido-7.1` / `ido-5.3` / `ido-6.0` / `ido-5.2` switch dispatch difference is controlled: identical
source and flags across five IDO drivers produce score **0** under `ido-7.1-ncc` and **830** under the four C `cfe`
drivers.
