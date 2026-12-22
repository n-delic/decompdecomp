---
title: IDO -O1 sequence player voice handler: three float conversions m2c lost, typed records, and the low byte written first (19718 -> 1130 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
families: m2c_lost_unsigned_conversion_store, m2c_equal_else_ladder_default_goto_switch, guarded_counter_copy_do_while_for, masked_word_stages_compound, ido_sum_operands_exchange, byte_sum_field_member_index, constant_field_store_pair_target_order, repair_load_condition_inline
---

## What the function looked like and the exact compiler and flags

An N64 puzzle game's sequence player callback, 1197 instructions, `ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul` (the function's own profile, unchanged). It takes a message, then walks the voices: volume and pan
updates, and a command byte read from a 256-byte ring buffer whose bits say what follows (pitch, volume, pan,
instrument, sample offset, note on, tempo). The saved best stood at 19718 with four `unset_tN` registers, 124
instructions short, and several sessions gave up on it as structural.

## The source change, and the measured result before and after

Written once from the target with records (player, voice, bank, parameter, message), one local per `spXX` slot in
descending order, a `switch` on the message type and `for` loops: 1130 at the first compile, registers only. The last
edit was the operand order of the byte pair:

```c
pitch = (p->buf[hi] << 8) + p->buf[lo];   /* 1130: the low byte is computed first */
pitch = p->buf[lo] + (p->buf[hi] << 8);   /* 0: the high byte is computed first, as in the target */
```

What the draft had wrong, each a rule in decomp-repair #4642. Applied greedily from the saved best they reach 0:

| step | score |
| --- | --- |
| saved best | 19718 |
| `v->vol = (u16) (scale((f32) v->raw) * (f32) p->master / 16.0f);` put back three times (m2c kept only the call) | 7864 |
| `if (E == 0) .. else { if (E != 1) { if (E != 4) .. goto L` as a `switch` with a default | 5691 |
| counted loops with a copied counter, or a goto to the step, as `for` | 3867 |
| the 16-bit word staged with `&= 0xFFFF; >> 14; &= 0x3FFF` instead of temporaries | 2223 |
| sums written the other way round where the target loads the first operand first | 1710 |
| `(*(u8 *)((s8 *)(&p[i]) + K))` as an element of a member array | 620 |
| two constant stores in the target's order | 204 |
| a repair's staged load back in its condition, an unread scalar dropped (one frame step of 8 bytes) | 0 |

The multiplier has to be a record member. As a cast read, `*(s16 *) ((s8 *) p + 0x157C)`, IDO keeps the call's result in
`$f20`, saves it in the prologue and grows the frame: 1525 against 126 with the other edits in place.

The inline conversion is recognised by `cfc1; ctc1; cvt.w.s; cfc1; andi 0x78` with `lui $at, 0x4F00`; the `andi 0xFFFF`
after its join is the `(u16)`. The `unset_tN` that m2c reads after the join are the locals reloaded there: the frame slot
in `lw $tN, 0x50($sp)` names them.

## Failed experiments that would otherwise be repeated

- The byte pair's high byte as `* 256`, `(u32)` casts on either operand, `1 + rd`: 1130, no change.
- `p->buf[((u8) (rd + 1)) & 0xFF]` for `p->buf[(u8) ((rd + 1) & 0xFF)]`: 1930. One mask only for the high byte: 2465.
- The pair in two statements, `pitch = hi << 8; pitch += lo;`: 1970.
- From the saved best, none of 596 children of the library before these rules improved it.
- Several of the edits are worse alone on the saved best (the loops 20473, the staged word 20746, the staged load 20436):
  put the lost conversions back first.

## What is controlled evidence and what is one function

One function. The order in which IDO `-O1` evaluates a sum's operands agrees with
`ido-o1-sample-bank-loader-from-draft.md` (the byte sum's high half first). The rule for the conversions knows the
divisor 16.0f only: a rule cannot yet write a float literal from a `lui` word, which is on the repair list.
