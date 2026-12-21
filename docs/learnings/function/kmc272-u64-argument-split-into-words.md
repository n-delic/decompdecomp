---
title: A 64-bit call argument m2c split into two words goes in one *(u64 *)p (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 scheduler's task starter (66 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) ends by handing the
RDP its next display list through libultra's `osDpSetNextBuffer(void *bufPtr, u64 size)`. The target:
`lw $v0, 0x54($s2); lw $a0, 0x50($s2); lw $a2, 0x0($v0); jal; lw $a3, 0x4($v0)`. m2c saw two words loaded from one
pointer and wrote three arguments, `f(*(s32 *)(p + 0x50), t2[0], t2[1])`, with an empty `s32 f();` prototype. The
saved best scored 10: every instruction right, the two words in `$a1`/`$a2` instead of `$a2`/`$a3`.

The source change, and the measured result before and after (scores, the judge used):

`f(*(s32 *)(p + 0x50), *(u64 *)t2)`: one 64-bit argument. o32 puts a 64-bit argument in an even/odd register pair,
skipping `$a1`, so the halves land in `$a2`/`$a3` (high word at offset 0, big-endian). 10 -> 0 in `fast_judge.py` and
in the app's judge; the prototype can stay `()` (the default promotion keeps the `u64`) or become `(void *, u64)`,
both 0. decomp-repair rule `word_pair_u64_argument` writes it (`p[0], p[1]`, `*p, p[1]`, `p->unk0, p->unk4`), guarded
on the target loading an argument pair from offsets 0 and 4 of one base.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` on the saved best: 306 children, none below 10.
- `signatures.py` advised "drop `t2[1]`" (it counts C parameters, not o32 slots) and called `osGetTime()`'s result
  unread (it checks only `$v0`; the target reads the low word in `$v1`). Both are wrong leads for 64-bit values
  (repair list 1797894061-f38b).

What is controlled evidence and what is one function:

One function. The register pair rule is the MIPS o32 calling convention, so the shape holds for any callee with a
64-bit parameter after a 32-bit one (libultra's `osDpSetNextBuffer`, `osSetTimer`'s `OSTime` arguments).
