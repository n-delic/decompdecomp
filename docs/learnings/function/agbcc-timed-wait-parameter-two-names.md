---
title: A timed-wait state function: a field read through the parameter's other name, staged flag bytes and an early return
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 74-instruction object state function (GBA, `old_agbcc -mthumb-interwork -O2`): a loop counting a timer field down
while testing its low bits, then a chance roll, a sprite spawn and two bits set in the object's flag byte. The target
keeps the object in two saved registers (`adds r5, r0` then `adds r4, r5`): a flag sprite pointer and the flag byte are
reached through `r5`, the timer and positions through `r4`. Saved machine draft: 1055 in the app's judge.

The edits from the draft, judged by the app's judge (a lower score is closer):

- the flag tail `p->a = 0; p->f = (u8) (4 | p->f | 8);` as a zero local and the flags staged in another, the zero stored
  between the two ORs: 1055 -> 620 (the library rule `thumb_or_chain_around_zero_store` writes this);
- a table of bytes read as `*(s32 *) (D + i)` where the target has `ldrb`, written `D[i]`: with the above, 620 -> 10
  (`thumb_word_cast_byte_array_element`). Alone it is worse (1135);
- two reads of one member through the copy (`arg0 = arg0_in;`) in place of the parameter's own name: 10 -> 5 -> 0
  (rule `parameter_copy_access_swap`, decomp-repair #5101).

The draft also held an unused `long long` copy of the timer inside the loop. It can't go on its own (1130: the loop's
branch inverts and the known-zero timer is kept in `r6` for the flag tail). The faithful form is the loop written
`for (;;) { ...; if (--p->timer != -1) return; }` with the other branch's code after the `if`, no `else`: exact (0).
`if (--p->timer == -1) continue; return;` is exact too.

Failed on the way: `do { } while (--p->timer == -1);`, `while (1)` with `continue`/`break` inside an `if`/`else` and
`goto` forms (1155-1175); the two flag bits as bit-fields (240 with the other edits); `-O1`, `agbcc` (worse).

This is one function; only the scores above are measured.
