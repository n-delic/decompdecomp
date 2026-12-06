---
title: m2c's unaligned record copy with a byte-typed first word is still a char-record assignment
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-06
families: unaligned_stack_struct_copy, nested_guard
---

What the function (or case) looked like and the exact compiler and flags:

A 139-instruction N64 controller-pak save loader (SN GCC 2.8.1, the flags above). It copies a 16-byte game-name
record from rodata to the frame with `lwl/lwr` + `swl/swr` pairs and passes `&name` to `osPfsFindFile`'s `u8 *`
parameter. m2c wrote the copy as four `spNNN = M2C_UNALIGNED32(M2C_FIELD(&D_800017C0, M2C_UNK *, k));` lines and,
because the address goes to a `u8 *`, declared the first word `u8 sp318;` and the rest `M2C_UNK`.

The source change, and the measured result before and after (scores, the judge used):

`unaligned_stack_struct_copy` only accepted word-typed declarations, so it never fired on this draft. The library's
chain from the m2c draft stalled at 4037 (word_block_copy, compound_compare_constant_local, inverted_guard_ladder,
goto_shared_tail, pointer_byte_step_all, stack_object_size). Writing the run as one `char data[16]` record assignment
(`sp318 = *(__repair_bytes16 *) &D_800017C0;`) took that chain state from 4037 to 0 in one step (fast_judge, the app's
judge). The family now accepts a byte or halfword type on the first destination only (decomp-repair PR #2704).

The hand match also needed `if (err != 5) { if (err == 0) ... }` kept as nested ifs: written `err != 5 && err == 0`
fold-const drops the `!= 5` test (1246); `nested_guard` already finds that step.

Failed experiments that would otherwise be repeated:

A record of `s32 w[4]` instead of `char` bytes gives aligned `lw/sw` (2400): the record must be byte-aligned to keep
`lwl/lwr`. The 0x220-byte frame-to-global copy loop scores the same as a struct assignment, so it is not a gap.

What is controlled evidence and what is one function:

One function; the score of each step is measured with the app's judge. The family's unit tests are controlled.
