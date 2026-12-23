---
title: Functions that only match at -O1 sit between functions that only match at -O2
kind: finding
compiler: old_agbcc -O1 and -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA project built with
`old_agbcc -mthumb-interwork -O2`, where several functions near each other only matched with `-O1`.

The source change, and the measured result before and after (the app's judge): each matched source of the functions
over 5 instructions in the first 0x6800 bytes of code was judged at both levels. Functions that score 0 only at `-O1`
have neighbours on both sides whose matched sources score 0 only at `-O2` (240 to 1780 under `-O1`); most small ones
score 0 at both. So the level does not look like a property of an address range.

Failed experiments that would otherwise be repeated: assuming `-O1` for a whole address range. A source that fails at
`-O1` was written for `-O2`, so this does not prove the original level of any single function either: a `-O1` match can
also make up for a source shape that is still slightly wrong (one was at 10 under `-O2` and 0 under `-O1`).
