---
title: GBA flag timer loop over one-byte packed records
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction GBA loop over ten flag bytes (two one-bit flags and a 6-bit timer) in an object, reading two key
words. old_agbcc -mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used):

The app's judge, 0 (byte-identical):
- `__attribute__((packed))` bit-field record (size 1) and `f = &arg0->f[i];` inside the loop body. A pointer stepped
  in the `for` header instead compiled bit tests as `movs; ands`.
- The first key word read in the body (`if (D & bit)`), so loop motion hoists it after the mask constant.
- The flag test as `(s32)(*(u8 *)f << 30) < 0`, a `do { f->b = 0; } while (0);` clear, and the timer re-read into the
  signed local before its zero test (`t = f->timer; if (t == 0)`).

Failed experiments that would otherwise be repeated:

An unpacked record (4 bytes, wrong stride), `f->timer == 0` (400: `movs 0xfc; ands`), `f->b` in the test (1235), a key
word held in a local before the loop (1035-1440). prove_chain (all families) stopped at 530.

What is controlled evidence and what is one function:

One function. Repair request 1798036490-fe17.
