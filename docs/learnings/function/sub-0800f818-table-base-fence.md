---
title: a table base fenced in do-while before the index load swaps two literal-load registers (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 118-instruction Thumb actor updater that rolls a random number against a byte table indexed by a global:
`ldr r1, [pc]` (table), `ldr r2, [pc]` (`&index`), `ldrb r2, [r2]`, `adds r1, r2, r1`, `ldrb r1, [r1]`.

With `x < TABLE[INDEX]` (or `*(TABLE + INDEX)`) the two `ldr` registers came out exchanged, the only two differing
rows (score 10). The source that matched puts the table address in a local under three `do {} while (0)` wrappers,
before the index is read:

`x < ({ u8 *t; u8 i; u8 v; do { do { do { t = TABLE; } while (0); } while (0); } while (0); i = INDEX; v = t[i]; v; })`

Judged by the app: 10 before, 0 (byte-identical) after.

Failed experiments: 0, 1 or 2 wrappers around the same assignment give 30 (worse than the plain expression), and 3 to
6 give 0, so adding one wrapper at a time never looks like progress. Wrappers around the index read or the element
read change nothing. Plain locals for base and index, inline helpers, and struct or array declarations of the table
stayed at 10 or worse. `prove_chain.py --families all` found no child better than 10.

Also needed earlier in the same function (one function each): a `volatile` halfword read in one of two inline handle
resolves and the never-true `if (p & 0x10000) p = 0;` in the other.

Why the wrappers matter is a hypothesis: loop notes raise the weight of the base's references in register allocation.
