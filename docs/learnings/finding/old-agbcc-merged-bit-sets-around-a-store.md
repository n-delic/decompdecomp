---
title: old_agbcc: two bit sets around a store are one-bit bit-field writes, not a merged OR
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

An 86-instruction object state function (a `u32` countdown, then a screen-edge check) ends with `movs r0,#4; ldrb r1,[r4];
orrs r0,r1; movs r1,#0; str r1,[r4,#0x20]; movs r1,#8; orrs r0,r1; strb r0,[r4]`: the byte is read once, one bit is set,
a callback pointer is cleared, a second bit is set and the byte is stored once.

m2c writes `p->m20 = NULL; p->m0 = (u8) (4 | p->m0 | 8);`. The source that matches is `p->bit2 = 1; p->m20 = NULL;
p->bit3 = 1;` with one-bit `u8` bit-fields. Judge: the app's (standalone judge-worker, then `compile_and_diff`).

- On the saved best, the bit-field split alone: 935 -> 220.
- The same split as `m0 |= 4; m20 = NULL; m0 |= 8;`: 290, so it is not the same code.
- With the other two changes (another byte's `|= 0x20` / `&= ~0x20` as a one-bit bit-field, whose clear mask is built
  from the `0x60` just stored (`subs r0, #0x81`), and a resolved-handle read written as in the matched siblings): 0.

Failed: `prove_chain.py --families all` on the saved best (625 children) found no improving child.
One function; only the judged scores above are controlled.
