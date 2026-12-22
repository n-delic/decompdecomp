---
title: A target that shifts a saved register in place wrote the parameter itself (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 37-instruction N64 channel volume setter, built with `-g` like its neighbours. The target shifts a saved
register in place in a branch-likely slot (`beql ...; srl $s1, $s1, 1`) and falls through to the call.

The m2c draft held the result in its own local and tested the flag negated (`if (!(flags & X)) v = volume >> 1;
else v = f(volume >> 1);`). Writing `if (flags & X) volume = f(volume >> 1); else volume >>= 1;` and reading
`volume` afterwards was exact. Measured with the app's judge under `-g`, from the saved best at 370: arm order
alone 370, parameter reuse alone 400, both 0. The same best without `-g` was 530.

Failed: a late copy of the parameter (230 under `-g`), dropping m2c's index copies (370). Opening the
`do { } while (0)` fence was not needed (385 alone).

The pair is decomp-repair's rule `shifted_parameter_result_in_place` (checked: one child from the draft, judged 0;
none from the fixed source). One function.
