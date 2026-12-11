---
title: A byte local and separate loop tests preserve two explicit MIPS byte masks
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-11
---

A 50-instruction N64 glyph scanner reads an unsigned byte and checks two
sentinels with bitwise `&`. Its target has `lbu` followed by an explicit
`andi ..., 0xff` before each test. The saved candidate's wide local and
comma-expression `while` compiled without the two masks. It measured 220,
with the missing masks and four dependent register differences.

Use a `u8` sentinel local. Read it and test the sentinels before entering
a `for (;;)` loop. After the original body, apply the existing width check
before reloading the byte. Continue only if the second sentinel test passes.
Preserve the guard expressions and the reads within the body.

| Trial | Score |
| --- | ---: |
| Saved word-local comma-while | 220 |
| Byte local, separate guards, original body | 0 |
| Same guard change with a halfword local | 300 |
| Byte local and split guards, also caching the separate glyph lookup byte | 200 |
| Saved source with `-fno-expensive-optimizations` | 220 |
| Saved source with `-fno-cse-follow-jumps -fno-cse-skip-blocks` | 220 |

The running app judged the 220-to-0 candidate byte-identical under the existing
KMC profile. The `narrow_byte_guard_loop` repair generated one candidate from
the saved source and target assembly. The linked judge scored that candidate 0
under the same KMC profile. The hand-written candidate was also exact with SN GCC 2.7.2
(`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`). The
counterexamples quantify how this source responds to specific changes. Which
compiler pass retained the masks remains a hypothesis.
