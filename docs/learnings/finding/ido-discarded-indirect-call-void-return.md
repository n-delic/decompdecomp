---
title: ido discarded indirect call void return
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

Two 26-instruction twins in an N64 game (IDO 7.1, the profile above): a constructor-like call returns an object, and
when it is not NULL the function makes two virtual calls through the vtable at `obj+0x1A0`, the second after
reloading the object from its stack slot: `lw $v1,0x24($sp); lw $v0,0x1A0($v1); lw $t9,0xAC($v0); lh $t0,0xA8($v0);
jalr $t9; addu $a0,$t0,$v1`. The saved best (m2c, both at 15) loaded the second vtable pointer into `$a2`.

The source change, and the measured result before and after (scores, the judge used):

The only edit needed: m2c's function-pointer type `M2C_UNK (**)(void *, s32, M2C_UNK)` (and the second call's)
written `void (**)(...)`, as the calls' results are discarded. 15 -> 0 for both functions with the app's judge
(fast_judge and `compile_and_diff`), with m2c's temps, casts and `sp24` local left as they were. A word-returning call
keeps `$v0` defined after it, so the pointer reloaded after the first call avoided `$v0`. The decomp-repair family
`discarded_indirect_result_void` (RetroReversing/decomp-repair#2670) proposes it for every bare call through a field
or a cast function pointer; `discarded_result_void` already did it for named callees.

Failed experiments that would otherwise be repeated:

* Reloading the vtable through the saved object, reusing one temp for both vtable pointers, swapped declarations,
  block-scoped temps (a Haiku session, 15-40): the return type was the cause, not the temps.
* Keeping `M2C_UNK` but typing the temps `s32 *` (15) or inlining the 0x1A0 reads into each use (40).
* A related loop in the same game (one vtable call per element of a counted pointer array, `lw $v1,0xB8($a1)` in the
  target, `$v0` in every candidate) did not move with this edit nor with: u8/s32/u16 count locals, declaration orders
  (24), block-scoped or named vtable/offset/function-pointer locals, cfront-style `__mptr` entries, an embedded base
  at +8, pointer walks, comma forms, fences on each statement, `register`, other IDO flag sets (`-mips1`, `-g3`, `-O3`,
  IDO 5.3: 15 or worse). Still 15.

What is controlled evidence and what is one function:

Two functions (twins), measured with the exact judge; the minimal edit was isolated by bisection from a full struct
rewrite (which also matched) down to the return type alone. Why IDO keeps `$v0` busy is inferred from the
allocation, not read from its source.
