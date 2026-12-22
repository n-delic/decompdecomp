---
title: an m2c draft that reads an allocator's result after calling it as void, under -g
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 49-instruction object constructor (allocate, fill, store two callbacks, register). `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.
The target keeps the allocator's result (`jal`; `addu $s2, $v0, $zero`), but the allocator's matched C returns
nothing, so m2c declares it `void` and reads an unset local (`allocObject(0x5C); temp_s2 = unset_v0;`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge, function's own profile (without `-g`): 693. `-g` added: 533 for the same source, 5 for an earlier
agent's variant of it. From that variant, one step, `temp_s2 = allocObject(0x5C);` with a pointer return type
(decomp-repair `void_call_unset_v0_capture`), gives 0. From the 533 source `prove_chain.py --families all` reaches 0
in three: `statement_slide` (200), `member_address_respell` (5), `void_call_unset_v0_capture` (0). A typed rewrite
(record for the object, indexed `for`, the pointer result declared) was 0 at the first compile.

Failed experiments that would otherwise be repeated:

Without `-g` the register and frame rows stay (693, and 160 for the typed rewrite): change the profile first.

What is controlled evidence and what is one function:

The scores are one function. The library already has every step; what was missing is running them under the closer
`-g` profile the history had recorded.
