---
title: SN64 assembler pairing and staged byte-index address arithmetic
kind: function
compiler: SN64 GCC 2.7.2 build 0001 with ASN64 build 0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

An N64 display-list state machine combines a switch table, COP1 doubleword
loads and spills, and two addresses computed from unsigned-byte indices into
a 1296-byte record table. Both tested profiles use the same pinned build
0001 C and C++ frontends and preprocessor. The installed C frontend hashes
matched. Build 0001's assembler emitted pairs of singleword COP1 operations
where ASN64 build 0004 preserved the target's doubleword operations.

- The same starting source scored 2,850 with the stock assembler and 450
  with build 0004. The stock switch table entries were displaced by eight
  bytes, consistent with two extra prologue instructions. Under the
  alternate assembler the existing table mapped and linked with the target
  contents.
- Matching the real word-argument signature of a HUD lookup removed a
  redundant delay-slot byte mask. Binding a fresh arena pointer for each
  allocation through the qualified global restored two load instructions.
  Staging the floating threshold before the actual reset store placed that
  store in the floating branch's delay slot. These edits reached 25 with
  the alternate assembler.
- Spelling the three HUD addresses as a pointer minus the negated
  displacement kept their ADDU operand order and reached 10. Only the two
  record-address additions differed. Bind the byte as a signed word `i`,
  then compute `u32 offset = ((i * 5) << 4) + i; offset = (offset << 4) + bias;`
  and form `(void *)((u32)offset + (u32)base)`. This exposed the intermediate
  to allocation and preserved the target's offset-first ADDU order. The
  signed stages are bounded by the 0–255 input.
- Simply commuting pointer addition kept the original operand order. An
  offset-first unsigned sum with an unstaged multiply commuted the addition
  but changed the scratch register used for the constant bias. The measured
  decomposition preserved both choices.

The linked application judge verified all 1,238 instructions and the jump
table at score 0. An exact experimental compiler receipt was promoted to a
per-function match after revalidation. The Rust `biased_byte_stride_chain`
repair reproduced 10→0 with its combined child, and each single-address
child scored 5. This is one measured function.
[decomp-repair #2898](https://github.com/RetroReversing/decomp-repair/pull/2898)
