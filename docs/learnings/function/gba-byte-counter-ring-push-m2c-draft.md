---
title: m2c's byte-counter push into an array inside a record (Thumb): wrong stride and width in the draft
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 20-instruction GBA leaf, `old_agbcc -mthumb-interwork -O2`: push a word into a 256-entry array at a `u8` counter that
follows it in the record (`ldrb; adds #1; strb; lsls #24; lsrs #22; str`).

m2c's draft read the counter into a temp, stored it back plus one, then stepped a **guessed struct pointer** by
`(u32) (t << 0x18) >> 0x16` (scaled again by that struct's size) and stored the guessed `u8` member: a different program
at 840 in the app's judge. The fix is the record:

    queue->entries[queue->head++] = value;    /* 0, also with `u8 t = queue->head++;` first */

A cast pointer plus byte offset, `((s32 *) ((u8 *) arg0 + 0x1E10))[...]`, keeps one register and one `adds` wrong (215):
index a member of a record.

The 270 children of `prove_chain --families all` had none that improved. decomp-repair rule
`thumb_byte_ring_push_member_array` writes it from the draft (one child, 840 -> 0, app judge).

Rule-writing note (one observation): `(?P<n>@INTEGER@)` did not match the hex literal `0x2210` in a named group with the
built binary; `(?P<n>0x[0-9A-Fa-f]+|\d+)` does.
