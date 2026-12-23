---
title: A callback stored by value and a one-bit clear only match together (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA object setup function of 38
instructions, `old_agbcc -mthumb-interwork -O2`. It stores a callback's address into a record and clears bit 4 of a
byte (`movs r0, #0x11; rsbs r0, r0, #0; ldrb; ands; strb`). m2c declared the callback `extern M2C_UNK sub_X;` and
stored the name by value, which loads the word at the function, and wrote the clear as `(u8)(-0x11 & p->b)`.

The source change, and the measured result before and after (scores, the judge used): the app's judge (standalone
worker, then confirmed by the app) scored the draft 350.
- `void sub_X(void);` in place of the data declaration (so the name is its address): 950 alone. The address load it
  removes changes how the later mask constant is derived.
- The clear as a bit-field store (`byte_mask_bitfield`): 350 alone.
- Both: 0. A greedy chain over every family found nothing from 350; `prove_chain --combine 10` reaches 0
  (decomp-repair rule `thumb_code_symbol_value_address`, #4859).

In a typed rewrite one more thing mattered: the `2` stored ahead of two zero stores was materialised first only
through a narrow local (`u8 two = 2;`); the draft already had a local for it.

Failed experiments that would otherwise be repeated: `&sub_X` with the data declaration kept is the same 950 alone.
In the typed rewrite, an 8-bit-field layout for the middle byte gave `subs` off the stored 2 (the target loads `0xF7`).

What is controlled evidence and what is one function: one function.
