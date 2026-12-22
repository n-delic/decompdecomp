---
title: IDO -O2, a packed-float copy picked by a bit mask, unrolled with an if/else body: one while loop, a word mask, one record pointer and two stepping cursors
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 152-instruction N64 keyframe step: a loop over animation channels, a three-case switch whose arms make the same call, a scan for the
mask's first set bit, a copy of up to four floats (the next packed one where the bit is set, `0.0f` where not), then sums of neighbouring
values under the mask's bits. Its profile was `-O1`, and the permuter tuned it there from 35870 to 23873. `sdc1 $f20`, `beql`/`bnel` and
filled delay slots say `-O2 -mips2`: the saved best scores 17952 there, m2c's own draft 18582, a plain rewrite 1840 to 2300.

Symptoms at the right profile: `andi $a3, $a1, 3; negu $a3, $a3; beqz` before a loop, then four copies of a body with a branch in it;
`sra $t1, $v1, 1; ...; or $v1, $t1, $zero` for a halfword mask with no `sll 16`; `addiu $a2, $a2, 8; bnel ..; lw $a2, 8($s0)`.

What matched (isolated judge, then the app recorded 0 through `suggest` with the source and the profile):

1. The scan is `do { if (mask & 1) { break; } ... } while (n != 0);`. `while (n != 0 && !(mask & 1))` puts the test at the bottom as
   well (2875 against 2300).
2. The record pointer is one local: `key = chan->key; if (chan->time == key[1].time) { key++; chan->key = key; mask = key->mask; .. }`:
   2295 -> 505. `chan->key++` and reads through `chan->key` make a second register. The read after the block goes through it too
   (`key = chan->key; mask = key->mask;`), 515 -> 450.
3. The copy loop's steps in the order `dst++; mask >>= 1; n--;`, the scan's with `mask` last: 450 -> 0. All 36 orders of both were judged;
   only this order of the copy loop is exact, with any scan order that shifts the mask last or steps `dst`, `mask`, `n`.

From m2c's draft the same function is a chain of library steps (decomp-repair #4553): `ido_countdown_remainder_unrolled_for` (now with an
if/else body) 18582 -> 7070, `masked_neighbour_sums_two_cursors` 5670, `stepped_record_pointer_one_local` 5640,
`halfword_shift_mask_word_local` 2205, `nested_ne_else_arm_three_case_switch` 1795, `pointer_byte_step_all` 145,
`temp_store_past_local_updates` 45, `disjoint_local_merge` 5, `loop_index_inline` 0.

Failed: `key = ++chan->key` (2925); `key = chan->key + 1` compared through `key->time` (515, no better than 2); stepping `chan->key`
itself beside the local (1575); a wide local for the `sdc1` slot (earlier agents: the slot is only the saved `$f20` that holds `0.0f`);
the two sum cursors as new block locals (1045 against 520 for the draft's own two).

The mechanism of each step is observed on this one function, not isolated; the rules' children are controlled (each score above is a
rule applied to the previous result).
