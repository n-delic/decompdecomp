---
title: unread leading parameter shift
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:
A 9-instruction N64 countdown (`if (p->count > 0) { --p->count; return 1; } return 0;`), gcc-2.7.2-kmc, `-G0 -mips3 -mgp32 -mfp32 -O2`. The saved best was adapted from a look-alike's C and kept its `(Instance *instance, void *signal)` signature and `((int *)signal)[1]`; the target loads and stores `0xc($a0)` and never reads `$a1`.

The source change, and the measured result before and after (scores, the judge used):
Drop the unread leading parameter and write the index at the target's offset (`[1]` -> `[3]`): 300 -> 0 (app judge). decomp-repair `unread_leading_parameter_shift` reads the target's assembly (argument registers read before written must be exactly `$a0..$a(m-1)`, no calls) and offers the drop (`unread_leading_parameter_drop`) and the drop with the offset retarget (`unread_leading_parameter_retarget`).

Failed experiments that would otherwise be repeated:
The drop alone leaves `[1]` (offset 4 off `$a0`) and the retarget alone still reads through `$a1`; neither improves the score alone, so one child must carry both. `skipped_register_parameter` only adds parameters and `unused_parameter_drop` only drops the search's own `unused_parameter` names.

What is controlled evidence and what is one function:
One function; the child was produced by the module from the saved source and the target's assembly and judged 0 in the app's own judge.
