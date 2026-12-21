---
title: A crash report's u64 registers masked to their low word, and a clean rewrite under the right build (29048 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 557-instruction N64 crash screen's report (frame 0x240): it formats the faulting thread's PC, bad address,
name and id, the cause, the build date, the hardware, RCP, IO, RAC, RDP, RSP and PIF versions, then either an
error string, or the FPCSR/RA/SR, or all 29 general registers of the thread's context (`%8.8LX`), and a stack
check line, each with `sprintf` into a 256-byte stack buffer and a draw call. The saved best (29048) was the
machine draft tuned under `sn-n64-272-0004`; the function was built with `sn-n64-272-0006`, same flags.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target (typed thread and context records, two `char[256]` buffers, the libultra
`__OSThreadContext` register order) scored 22056 under 0004 and 1750 under 0006 (`fast_judge.py --toolchain
--replace-flags`). Then, under 0006:

| edit | score |
|---|---|
| clean rewrite | 1750 |
| the HW version's `(u16)(w >> 8) / 10` as a signed int (`s32 hw = (w >> 8) & 0xFFFF; hw / 10`): the target divides with `mult` by 0x66666667, a `u16` operand is folded to unsigned (`multu` 0xCCCCCCCD) | 730 -> 530 |
| the RCP version register read `*(u32 *)0xA4300004` instead of the extern `D_A4300004` (finding literal-hardware-address-load-reuses-its-lui; decomp-repair `hardware_register_literal_read`) | 0 |

The decisive draft gap is the register dump: `ctx->at & 0xFFFFFFFF` on a `u64` member. SN GCC 2.7.2 (32-bit
registers) splits the DImode `and` into two word `and`s after cse, so the target loads 0 and -1 into saved
registers once (`addiu $s0, $zero, 0; addiu $s1, $zero, -1`) and every call has `and $a2, $a2, $s0; and $a3,
$a3, $s1`. m2c writes each argument as two words, `(T) (M2C_FIELD(p, s32 *, K) & 0), M2C_FIELD(p, s32 *, K + 4)
& ~0`, which cc1 folds to constants: the matched source with that spelling scores 30878. decomp-repair rule
`wide_field_low_word_mask` (#3980) writes them back as `M2C_FIELD(p, u64 *, K) & 0xFFFFFFFF`: 30878 -> 0, and
37141 -> 6402 on the raw machine draft.

The exact pair was applied through a `compiler_experiments` trial (0006) and `suggest`.

Failed experiments that would otherwise be repeated:

- `switch` on the RCP version instead of the `if`/`else if` chain: 530 -> 1520 (the target compares with `bne`).
- `volatile` on the version read (extern or literal): 530 and 950; a dead second assignment to make the load
  not single-set: no change.

What is controlled evidence and what is one function:

One function. The u64 mask split is a compiler fact about DImode `and` with a constant under 32-bit registers
and holds wherever m2c shows the `& 0`/`& ~0` word pair; the rule's `all` child was judged exact on this function
only. Queued for a builder: m2c's address-taken scalar buffers sized by the frame gap (1797892916-bbaa) and a
dividend retyped signed from the target's `mult` (1797892916-edb7).
