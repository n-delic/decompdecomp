---
title: IDO 5.3 keeps a tested condition's copy in the branch slot; IDO 7.1 propagates it
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Nine 14-instruction look-alike accessors in an N64 game whose project compiler is IDO 7.1
(`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): a byte flag tested, then a
check function called on a member, the result returned as a byte. The target reads
`lbu v1; sltu t6,$zero,v1; beqz t6; move v1,t6` (the copy in the slot). Every one stood at 15 (three register rows).

The source change, and the measured result before and after (scores, the judge used):

`return p[0x968] && check(p + 0xA54);` (or m2c's `v = v != 0; if (v) v = check(...) != 0; return v & 0xFF;`):
405 under IDO 7.1, which writes `sltu v1,$zero,v1; beql v1,$zero` (copy propagated); 0 under IDO 5.3 with its
default N64 flags. m2c's draft with the extra `temp_t6` copy scores 15 under both; the library's `copy_back_set`
removes it in one step (prove_chain, 79 children). All nine applied as per-function ido-5.3 profiles through
`compiler_experiments` + `suggest`.

Failed experiments that would otherwise be repeated:

Under IDO 7.1: declaration order, u8/u32 temporaries, `if`-assigned flag, explicit `(u8)` casts: 310 to 1322.

What is controlled evidence and what is one function:

Controlled: a homemade `return p[0x10] && g(p + 0x20);` shows the kept copy under ido-5.3 and none under ido-7.1
(tests/test_move_fingerprints.py). `move_fingerprints.kept_condition_copies` now reads this idiom from a target and
offers IDO 5.3 to the deep pass's exact-only profile probe when the function's own compiler propagates the copy.
