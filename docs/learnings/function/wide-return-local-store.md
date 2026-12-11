---
title: Widening a narrowed 64-bit return receiver and collapsing split +0/+4 stores under IDO 7.1
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [wide_return_local_store]
---

What the function (or case) looked like and the exact compiler and flags:

`aero-fighters-assaul` `func_80225424` (52 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The function calls a `u64`-returning callee (`func_8022B5E0(*arg1, arg2)`), advances `*arg1 += arg2`,
and switches on `arg2` (`1`, `2`, `4`, `8`) to store 1, 2, 4, or 8 bytes to `arg0`.
In the target assembly, `$v0` (high word of the big-endian o32 `u64` return) is stored at `0x0($s0)`
and `$v1` (low word) is stored at `0x4($s0)` for `case 8`, while `case 1`/`2`/`4` store `sb`/`sh`/`sw`
from `$v1` at `0x0($s0)`. The saved best (score 15, `fbeae665ac7348a3a64a`) narrowed the call receiver
`temp_ret` to `u32`, copied it into `u32 temp_v0` / `u32 temp_v1` with a `temp_ret = 0;` clobber, and
wrote `case 8` as two adjacent `u32` stores at `+0` and `+4`.

The source change, and the measured result before and after (scores, the judge used):

- Declared `u64 temp_ret;` instead of `u32 temp_ret;`, dropped `temp_v0`/`temp_v1` and `temp_ret = 0;`,
  used `(u8) temp_ret`, `(u16) temp_ret`, `(u32) temp_ret` in cases 1/2/4, and collapsed the two
  adjacent `+0`/`+4` 32-bit stores in `case 8` into a single `*((u64 *) arg0) = temp_ret;`.
- Measured with `fast_judge.py` and `compile_and_diff` (`setup.py try`): **15 -> 0** (byte-identical,
  revision `cf82441b394678eb4c1b`).
- Automated in `decomp-repair` as Rust-only family `wide_return_local_store`
  (`RetroReversing/decomp-repair#2949`); its exact emitted child from the saved best was verified at
  score **0** with `fast_judge.py`.

Failed experiments that would otherwise be repeated:

- Splitting a `u64` temporary manually via `(u32)(temp >> 32)` and `(u32)temp` (earlier attempts
  scored 3050-3399): under IDO 7.1 `-O2 -mips2`, the explicit 64-bit shift causes `arg0`/`arg1`/`arg2`
  to spill into `$s0`-`$s2` and grows the stack frame from `0x20` to `0x30`.
- Keeping `temp_ret` as `u32` and swapping/reordering `temp_v0`/`temp_v1` or dropping `temp_ret = 0`
  alone (earlier attempts scored 25-185) cannot put the high word in `$v0` and low word in `$v1`.

What is controlled evidence and what is one function:

One function (`aero-fighters-assaul` `func_80225424`, IDO 7.1 `-O2 -mips2`). Controlled evidence:
replacing only the narrowed receiver + split aliases + `+0`/`+4` word-pair store in the saved best
with a single `u64` receiver and `*((u64 *) arg0) = temp_ret;` moved the isolated and live judge score
from 15 to 0 with no other edits.
