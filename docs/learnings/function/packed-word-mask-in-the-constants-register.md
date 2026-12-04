---
title: A packed word whose mask is built in the constant's register, after the other half is shifted
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 32-instruction leaf of a GBA game that copies a few fields of a record into an object and packs two bytes into one
word. The saved best (the machine draft, score 15) differed in three register rows only: the target writes
`movs r2, #0xc0; ands r2, r4; lsls r2, r2, #0xa; orrs r3, r2`, ours `ands r4, r2; lsls r4, r4, #0xa; orrs r3, r4`.

The source change, and the measured result before and after (scores, the judge used):

`v = (a << 8) | ((0xC0 & x) << 0xA);` written as `v = a << 8; m = 0xC0; m &= x; v |= m << 0xA;`: 15 -> 0 (the app's
judge, byte-identical). The `({ s32 k = 0xC0; k &= x; k; })` statement expression in place is exact too, as is
`v = (a << 8); v |= ((m = 0xC0, m &= x) << 0xA);`.

Neither half is enough. With the mask in its own local but the word still one statement (`(m = 0xC0, m &= x) << 0xA`
inside it) the score is 90, and with the two assignments before the whole statement it is 280: the target loads and
shifts the other byte first. decomp-repair `constant_operand_local` had the local but left a site followed by `<<`
alone; it now takes it, and writes the word in two steps as the same child.

Also exact, by hand only: no temporary at all, with the packed word reading the record's byte again, or the byte just
stored into the object, in a clean typed rewrite.

Failed experiments that would otherwise be repeated:

- The whole library at 0.6.704 from the saved best (640 children, `prove_chain.py --families all --max-judged 0`):
  nothing improved on 15. From the 90 form `or_compound_steps` reached 0, but a greedy chain never steps to 90.
- The temporary typed `u8`, `u32` or `s32`, the byte stored by a chained assignment, a cast on the operand: all 15,
  identical instructions.
- Reading the record's byte again in the mask while the temporary still holds the first read: 370. Reading the object's
  stored byte there with the temporary kept: 15.

What is controlled evidence and what is one function:

The variants above are controlled, on one function under old_agbcc. That the constant needs a variable of its own for
the `and` to land in its register is the rule `constant_operand_local` already records; why the other half must be a
statement of its own is a hypothesis (the order the operands are expanded in), not checked in the compiler source.
