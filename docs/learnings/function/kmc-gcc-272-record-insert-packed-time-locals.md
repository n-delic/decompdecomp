---
title: KMC GCC record-table insert, a packed time computed through locals and loop inits sunk to the loop
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

A 623-instruction N64 function, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, that inserts a finishing time into a
five-entry record table (records of `char name[12]; u32 time;`, one row of five per track), once for the first
player and once more for the second when there are two. Each insert packs the time as
`(min << 26) + (sec << 14) + cs`, scans for the first slower record, shifts the rows below down with a string copy and
a word copy, and writes the name and time.

Judged with the app's judge, each step from the one before:

- Saved best (an m2c draft with byte-sum addressing and stray globals): 12905.
- Typed rewrite from the target: `TimeRecord gTimeRecords[][5]`, the player records as the matched neighbours declare
  them (`PlayerRec D_800954D0[]`, byte at +1, pointer at +0x1C, so `lbu 0($s6)` and `lw 0x1B($s6)` share a hoisted
  base), racer records of 0x2C8 bytes, `do { if (..) { ..; found = 1; } else { i++; } } while (i < 5 && found == 0);`,
  and an unused `char pad[24]` for the 0x50 frame: 5185.
- Racer 0's flag test and store (`if (i == 0 && R[0].fixed == 0) R[0].id = 7;` inside the loop) as address-named scalar
  externs `D_80151C02`/`D_80151C01`: the record spelling lets the loop optimiser hoist `&R + 2` and turns the branch into
  `beql`; the target rebuilds `lui/%lo` at each use: 4180.
- The packed time through locals, assigned in the order the target computes them, the sum in the target's tree:
  `sec = (s32) t % 60; cs = (s32) (t * 100.0f) % 100; min = (s32) (t / 60.0f); G = (min << 26) + (sec << 14) + cs;`:
  1620.
- `i = 0; found = 0;` moved from above those four statements to just before the `do`: 840 (alone from 1620: 840).
- The scan's compare as `rec.time > G` (it was `G < rec.time`): the target loads the record word first. 0 (alone from 1620: 780).

Failed experiments, all eight term orders of the single-expression sum (from 4180): `(sec<<14) + cs + (min<<26)` 4180, `(min<<26) +
(sec<<14) + cs` 7460, `(min<<26) + ((sec<<14) + cs)` 4860, the other five 7960 to 8580. Only `sec` as a local: 8170.
`t` as an f32 local with the expression unchanged: 7700.

What the library does: from the 1620 state `conjunct_relational_mirror` finds the compare (1620 -> 780) and
`statement_slide` stalls at 520, because each init has to drop four statements and each single move is worse.
decomp-repair rule `loop_start_inits_before_do` (#4796) moves both inits in one child (780 -> 0). The locals for the
sum and the scalar externs are on the repair list.

This is one function (two copies of each site in it); nothing here is a controlled test.
