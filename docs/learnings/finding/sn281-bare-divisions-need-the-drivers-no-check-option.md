---
title: Bare divisions under SN GCC 2.8.1 need the driver's -mno-check-zero-division
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281), and the original SN 2.7.2 packs
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags: the game code of an N64 game built with SN
GCC 2.8.1 (`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`, per-function `-mfp32` on many) divides bare:
`div $zero, rs, rt` (or `divu`) and then its `mflo`/`mfhi`, with neither the `bnez rt; nop; break 7` divide-by-zero
check nor the signed `-1`/`0x80000000`/`break 6` overflow check. 124 such divisions in its own code, none ever matched;
its library's 37 divisions keep both checks. cc1n64 writes every C division as the assembler macro `div rd,rs,rt` (or
`divu`, `rem`, `remu`; a quotient and remainder pair as `div rd,rs,rt; mfhi rd2`), and asn64 2.78 expands each one with
both checks. Even `div $0,rs,rt` gets them (and a trailing `mflo $zero`); only the two-operand machine form
`div rs,rt` (`ddiv`/`ddivu` too) is assembled bare.

The source change, and the measured result before and after (scores, the judge used): no source change. The SN driver
(consoles/n64/sn64.py and the gateway's sn64.rs) takes `-mno-check-zero-division`, keeps it from cc1n64 (which refuses
it: "Invalid option `no-check-zero-division'"), and writes each three-operand division as the two-operand instruction
and `mflo rd` (quotient) or `mfhi rd` (remainder). Judged with fast_judge.py (the app's judge-worker), same C, the
function's own profile with and without the option: a 1,387-instruction function 1610 -> 570 (its one divide was ~1000
of the score), a 1,003-instruction function 10112 -> 9792 (two divides; the rest of its difference is elsewhere). Both
the Rust and the Python driver give the same scores. Every original SN pack (sn-n64-281, 272-0001, 272-0001-as0004,
272-0004, 272-0006) compiles `a / b` and `a % b` bare with it and checked without it (tests/test_sn64.py).

Failed experiments that would otherwise be repeated: cc1n64 flags that later GCCs or other compilers have
(`-fno-check-zero-division`, `-fno-div-check`, `-fno-trapping-division`, `--no-divide-traps`, `-Wa,...`) are all refused
by cc1n64; rewriting to `div $0,rs,rt` still gets the checks from asn64. No signed-overflow-only variant exists: the
two-operand form drops both checks at once, which is what the game's code shows (its signed divisions have no
`break 6` either).

What is controlled evidence and what is one function: the assembler behaviour is controlled (hand-written assembly
through asn64 2.78, and every SN pack in tests/test_sn64.py). That the game's own code was built this way is one game,
read from all of its divisions. The profile probe (consoles/n64/profile_probes.py) offers the option for an SN function
whose target has a division with no `break` after it (`divides_without_traps`); agents add it per function with
compiler_experiments and suggest (guides/sn64.md). It is never a compiler range: the game's library keeps the checks.
