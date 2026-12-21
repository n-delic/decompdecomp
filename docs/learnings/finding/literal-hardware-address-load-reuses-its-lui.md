---
title: a load whose lui is in the load's own saved register reads a literal address, not a symbol
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 140-instruction N64 hardware-information banner reads the RCP version register once and keeps it across calls. The
target has `lui $s0, %hi(D_A4300004); lw $s0, %lo(D_A4300004)($s0)`; ours had the `lui` in `$v0`. Every other row
agreed (score 10). The profile in force was `sn-n64-272-0004`; the function was built with 0006 and the same flags.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` with `--toolchain` and `--replace-flags`; the 0 confirmed by an exact `compiler_experiments` trial.

| source | 0004 | 0006 |
|---|---|---|
| `x = D_A4300004;` (extern) | 190 | 10 |
| `x = *(u32 *)0xA4300004;` | 180 | 0 |
| `x = *(volatile u32 *)0xA4300004;` | 1490 | 710 |

A three-function snippet (load, call, use) gives the same three forms under both builds, so this is not the function's
register pressure:

- the symbol: `lui $v0; lw $s0, lo($v0)`
- the plain literal: `lui $s0, 0xa430; lw $s0, 4($s0)`
- the volatile literal: `lui $v0; ori $v0, 4; lw $s0, 0($v0)`

The likely reason, inferred from that output and not read in the dumps: a symbol's high half is a value of its own that
the allocator places, while a plain load from a literal stays one instruction that the assembler expands into the
destination. So the shared register tells the two spellings apart, and the literal must not be `volatile`.

What did not work: 15 or so spellings that kept the symbol (`volatile`, signedness, array extern, casts of its address,
statement and declaration order) and 311 library children, all 10 or worse.

decomp-repair family (and its pull request), or why there is none: `hardware_register_literal_read` (decomp-repair
#3923), a rule; `boot_variable_literal` already does it for the boot words at 0x80000300, seen with SN64 GCC 2.8.1.
